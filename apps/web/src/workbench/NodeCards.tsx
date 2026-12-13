import {memo,createContext,useContext,useRef,useCallback,useState,useEffect,type ReactNode} from 'react';
import {Handle,Position,NodeResizer,useUpdateNodeInternals,type Node,type NodeProps} from '@xyflow/react';
import type {CoreNode,ProjectGroup,ProjectAsset,RuntimeNodeTypeDefinition} from '@opendirector/contracts';
import {Icon} from '../ui/Icon';
import {useEditorRegistry} from './EditorHost';
import './motion-editor.css';
import {ContentContext} from './useNodeContent';
import {TimelineNode} from './TimelineNode';
import {observeNodeMotion} from './nodeMotion';
import {NodePreview} from './NodePreview';
import type {GenerationActivity} from './generationActivity';
import {NODE_TITLE_HEIGHT} from './nodeGeometry';
import {hasReferenceInput} from './referenceModel';
import {nodeIcons} from './nodePresentation';

export type CreationView=Node<{record:CoreNode;label:string;asset:ProjectAsset|null;versionCount:number;sizing:RuntimeNodeTypeDefinition['sizing'];referenceTargets?:string[];pending?:string;activity?:GenerationActivity;generatedResult?:string;generatedSequence?:number},'creation'>;
export type GroupView=Node<{record:ProjectGroup},'canvasGroup'>;
export type CanvasView=CreationView|GroupView;
export interface CardActions {
  enabled:boolean;single:boolean;rename:(id:string)=>void;
  editing:{id:string;editor:ReactNode}|null;
  ports?:{enabled:boolean;target?:{id:string;valid:boolean}|null;candidate:(id:string,side:'in'|'out')=>boolean|null;
    open:(id:string,side:'in'|'out',point:{x:number;y:number})=>void};
  resizeStart:()=>void;resizeEnd:(id:string,box:{x:number;y:number;width:number;height:number})=>void;
}
export const CardContext=createContext<CardActions>({enabled:false,single:false,rename:()=>{},editing:null,resizeStart:()=>{},resizeEnd:()=>{}});
export function NodeCard({id,data,selected}:NodeProps<CreationView>){
  const editors=useEditorRegistry();
  const actions=useContext(CardContext),node=data.record,icon=nodeIcons[node.kind]??'node';
  const content=useContext(ContentContext),editing=content.editor?.id===id;
  const latest=useRef(actions);latest.current=actions;
  const motionElement=useRef<HTMLElement>(null);
  useEffect(()=>{if(data.activity?.moving&&motionElement.current)return observeNodeMotion(motionElement.current)},[data.activity?.moving]);
  const previousCount=useRef(data.versionCount);
  const previousResult=useRef(node.currentResultVersionId),[arrival,setArrival]=useState<string|null>(null);
  const freshResult=previousResult.current!==node.currentResultVersionId&&data.generatedResult===node.currentResultVersionId&&
    (data.generatedSequence??0)>previousCount.current?node.currentResultVersionId:null;
  useEffect(()=>{
    if(previousResult.current!==node.currentResultVersionId){
      setArrival(freshResult);
      previousResult.current=node.currentResultVersionId;
    }
    previousCount.current=data.versionCount;
  },[node.currentResultVersionId,data.generatedResult,data.versionCount]);
  const updateInternals=useUpdateNodeInternals();
  useEffect(()=>updateInternals(id),[id,node.kind,node.binding.role,node.presentation.width,node.presentation.height,data.referenceTargets?.length,updateInternals]);
  const startResize=useCallback(()=>latest.current.resizeStart(),[]);
  const endResize=useCallback((_event:unknown,box:{x:number;y:number;width:number;height:number})=>latest.current.resizeEnd(id,box),[id]);
  const resizable=!data.pending&&data.sizing?.mode==='free';
  const historyButton=<>
      {data.versionCount>1&&<button type="button" className="node-history-trigger nodrag nopan nowheel" aria-label={`历史版本，共 ${data.versionCount} 个`}
        title={`历史版本，共 ${data.versionCount} 个（含当前版本）`}
        aria-expanded={content.historyId===id} disabled={!content.enabled} onPointerDown={event=>event.stopPropagation()} onDoubleClick={event=>event.stopPropagation()}
        onClick={event=>{event.stopPropagation();content.history(id)}}>{data.versionCount}<Icon name="chevron"/></button>}
  </>;
  return <article ref={motionElement} className={`creation-card${selected?' is-selected':''}${data.pending?' is-pending-creation':''}${node.locked?' is-locked':''}${actions.ports?.target?.id===id?(actions.ports.target.valid?' is-reference-target':' is-reference-rejected'):''}`}
    data-pending-creation={data.pending||undefined} data-generation-active={data.activity?.moving||undefined} data-testid={`canvas-node-${id}`} data-node-id={id} data-node-kind={node.kind} aria-label={`${data.label}节点：${node.title}`}>
    <header className="node-card-heading" onDoubleClick={event=>{event.stopPropagation();if(actions.enabled&&!data.pending)actions.rename(id)}}>
      <Icon name={icon}/>{actions.editing?.id===id?actions.editing.editor:<span title={node.title}>{node.title}</span>}
      {node.locked&&<span className="node-lock" title="内容已锁定，仍可调整布局"><Icon name="lock"/></span>}
    </header>
    <div className="node-card-body">
      {(['in','out'] as const).filter(side=>side==='in'?hasReferenceInput(node):!!data.referenceTargets?.length).map(side=>{
        const enabled=!!actions.ports?.enabled&&(side==='out'||!node.locked),candidate=actions.ports?.candidate(id,side);
        const label=side==='in'?'添加上游节点':'添加下游节点';
        return <Handle key={side} id={side} type={side==='in'?'target':'source'} position={side==='in'?Position.Left:Position.Right}
          className={`node-port node-port--${side} nodrag nopan${candidate===true?' is-candidate':candidate===false?' is-incompatible':''}`}
          role="button" tabIndex={enabled?0:-1} aria-label={label} title={side==='in'?'为此节点添加参考':'将此节点作为参考'}
          aria-disabled={!enabled} isConnectable={enabled} isConnectableStart={enabled} isConnectableEnd={enabled}
          onDoubleClick={event=>event.stopPropagation()} onClick={event=>{event.stopPropagation();if(enabled)actions.ports?.open(id,side,{x:event.clientX,y:event.clientY})}}
          onKeyDown={event=>{if(enabled&&['Enter',' '].includes(event.key)){event.stopPropagation();event.preventDefault();
            const box=event.currentTarget.getBoundingClientRect();actions.ports?.open(id,side,{x:box.x+box.width/2,y:box.y+box.height/2})}}}><Icon name="chevronRight"/>
        </Handle>;
      })}
      <NodeResizer isVisible={resizable&&!!selected&&actions.single&&actions.enabled}
        minWidth={data.sizing?.minWidth??180} minHeight={(data.sizing?.minHeight??120)+NODE_TITLE_HEIGHT} color="#b6a2f5"
        onResizeStart={startResize} onResizeEnd={endResize}/>
      <div className="node-content" onDoubleClick={event=>{
        event.stopPropagation();if(!data.pending&&!editing&&content.enabled)editors.resolve(node,'node.save_text')?.activate?.(node,content.edit);
      }}>{data.pending?<div className="node-creation-pending"><Icon name={icon}/><span role="status">{data.pending}</span></div>:node.kind==='timeline'?<TimelineNode node={node} layout={data.sizing?.timelineLayout} historyAction={historyButton}/>:editing?content.editor!.content:data.asset?<NodePreview node={node} asset={data.asset} id={`node:${id}`} nodeId={id} arrival={freshResult??arrival} onArrivalEnd={()=>setArrival(null)}/>:data.activity?null:<Icon name={icon}/>}</div>
      {data.activity&&!data.pending&&<div className={`node-generation-overlay${data.activity.moving?' is-moving':' is-static'}`} data-testid={`generation-activity-${id}`} aria-live="polite">
        {data.activity.moving&&<span className="node-generation-sheen" aria-hidden="true"/>}<span className="node-generation-phase" role="status">{data.activity.label}</span>
      </div>}
      {node.kind==='motion'?<div className="motion-node-actions">{historyButton}<button type="button" className="motion-editor-trigger nodrag nopan nowheel" aria-label="进入动效编辑器" title="进入动效编辑器"
        disabled={!content.enabled} onPointerDown={event=>event.stopPropagation()} onDoubleClick={event=>event.stopPropagation()}
        onClick={event=>{event.stopPropagation();content.motion?.(id)}}><Icon name="expand"/></button></div>:node.kind!=='timeline'&&historyButton}
    </div>
  </article>;
}
export function GroupCard({id,data,selected}:NodeProps<GroupView>){
  const actions=useContext(CardContext);
  return <section className={`canvas-group${selected?' is-selected':''}`} data-testid={`canvas-group-${id}`}>
    <header className="group-heading" onDoubleClick={event=>{event.stopPropagation();if(actions.enabled)actions.rename(id)}}>
      <Icon name="group"/>{actions.editing?.id===id?actions.editing.editor:<span>{data.record.title}</span>}</header>
  </section>;
}
export const canvasNodeTypes={creation:memo(NodeCard),canvasGroup:memo(GroupCard)};
