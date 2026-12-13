import {useEffect,useState} from 'react';
import type {CanvasReferenceCandidatesResponse,RuntimeCapabilityCatalog,ProjectProjectState} from '@opendirector/contracts';
import {readReferenceCandidates,type ConnectedMenu} from '../client/references';
import {Icon} from '../ui/Icon';
import {nodeIcons} from './nodePresentation';
import {referenceMessages} from './referenceModel';

export function ConnectedNodeMenu({projectId,connection,cursor,nodeTypes,disabled,onCreate,onPreview,localState}:{projectId:string;connection:ConnectedMenu;cursor:number;localState?:ProjectProjectState;
  nodeTypes:RuntimeCapabilityCatalog['nodeTypes'];disabled:boolean;onCreate:(kind:string)=>void;onPreview:(kind:string)=>void}){
  const [value,setValue]=useState<CanvasReferenceCandidatesResponse|null>(null),[error,setError]=useState('');
  const anchor=localState?.nodes.find(n=>n.id===connection.anchorNodeId);
  const temporary=anchor?.revision===0;
  useEffect(()=>{
    const abort=new AbortController();
    if(temporary)return ()=>abort.abort();
    void readReferenceCandidates(projectId,connection.anchorNodeId,connection.direction,abort.signal).then(value=>{
      if(abort.signal.aborted)return;
      if(value.changeCursor<cursor)setError('画布尚未同步，请重新打开菜单。');else setValue(value);
    }).catch(error=>{if(!abort.signal.aborted)setError(error instanceof Error?error.message:'连接类型读取失败，请重新打开菜单。')});
    return ()=>abort.abort();
  },[projectId,connection.anchorNodeId,connection.direction,cursor,temporary]);
  const candidates=temporary?nodeTypes.map(({definition})=>{
    const target=connection.direction==='downstream'?definition:nodeTypes.find(n=>n.definition.kind===anchor.kind)?.definition;
    const source=connection.direction==='downstream'?nodeTypes.find(n=>n.definition.kind===anchor.kind)?.definition:definition;
    const allowed=!!source&&!!target&&(target.kind==='timeline'?!!anchor.currentResultVersionId&&!!target.inputKinds?.includes(source.kind):
      source.kind!=='timeline'&&!!source.referenceTargets?.includes(target.kind));
    return {kind:definition.kind,allowed,reason:allowed?null:'REFERENCE_TYPE_NOT_ALLOWED'};
  }):value?.typeCandidates;
  return <><div className="menu-caption">{connection.direction==='upstream'?'添加上游节点':'添加下游节点'}</div>
    {error?<div className="canvas-menu-status" role="status">{error}</div>:!candidates?<div className="canvas-menu-status" role="status">正在读取可连接类型…</div>:
      nodeTypes.map(({definition})=>{const item=candidates.find(row=>row.kind===definition.kind);
        return <button type="button" role="menuitem" key={definition.kind} disabled={disabled||!item?.allowed}
          title={item?.reason?referenceMessages[item.reason]??'该类型暂不可用':undefined}
          onMouseEnter={()=>{if(!disabled&&item?.allowed)onPreview(definition.kind)}} onFocus={()=>{if(!disabled&&item?.allowed)onPreview(definition.kind)}} onClick={()=>onCreate(definition.kind)}>
          <Icon name={nodeIcons[definition.kind]??'node'}/>{definition.displayName}</button>;
      })}</>;
}
