import type {AssistantToolCall,AssistantToolsMediaEditData,AssistantToolsJobView,ProjectProjectState} from '@opendirector/contracts';
export interface AgentArtifact {nodeId:string;resultId:string|null;assetId:string|null;created:boolean;title:string;timeline?:{documentVersionId:string;subtitleVersionId:string};motion?:{workingRevision:number|null;dirty:boolean|null;published:boolean}}
export function collectArtifacts(calls:AssistantToolCall[]):AgentArtifact[]{
  const results=new Map<string,AgentArtifact>(),titles=new Map<string,string>(),ownedEdits=new Set<string>(),ownedRenders=new Set<string>(),ownedMotions=new Set<string>();
  const recovered=(task:AssistantToolsJobView)=>{
    if(ownedMotions.has(task.jobId)&&task.kind==='motion_render'&&task.status==='succeeded'){
      for(const output of task.outputs){if(!output.nodeId)continue;
        results.set(output.nodeId,{nodeId:output.nodeId,resultId:output.resultVersionId,assetId:output.assetId,created:true,title:output.title??'动效输出'});
      }
    }
    if(ownedRenders.has(task.jobId)&&task.kind==='timeline_render'&&task.targetNodeId&&task.status==='succeeded'){
      const output=task.outputs[0];if(output){const old=results.get(task.targetNodeId);results.set(task.targetNodeId,{nodeId:task.targetNodeId,resultId:output.resultVersionId,assetId:output.assetId,created:old?.created??false,title:output.title??old?.title??'时间线',...(old?.timeline?{timeline:old.timeline}:{})})}
    }
    if(!ownedEdits.has(task.jobId)||!['media_edit','asset_import'].includes(task.kind)||task.status!=='succeeded')return;
    for(const output of task.outputs){if(!output.nodeId)continue;const old=results.get(output.nodeId);
      results.set(output.nodeId,{nodeId:output.nodeId,resultId:output.resultVersionId,assetId:output.assetId,created:old?.created||output.nodeId!==task.targetNodeId,title:output.title??'编辑成果'});
    }
  };
  for(const c of calls){
    if(c.status!=='succeeded'||c.result?.status!=='succeeded')continue;
    const data=c.result.data as {node?:{nodeId?:string;title?:string}}|null;
    if(data?.node?.nodeId&&data.node.title)titles.set(data.node.nodeId,data.node.title);
    if(c.intent.name==='motion_edit'){
      const saved=c.result.data as {nodeId:string;resultVersionId:string|null;workingRevision:number|null;dirty:boolean|null;published:boolean;noChange:boolean};
      if(saved.noChange)continue;const old=results.get(saved.nodeId);
      results.set(saved.nodeId,{nodeId:saved.nodeId,resultId:saved.published?saved.resultVersionId:null,assetId:null,created:old?.created??false,title:titles.get(saved.nodeId)??old?.title??'动效节点',motion:{workingRevision:saved.workingRevision,dirty:saved.dirty,published:saved.published}});continue;
    }
    if(c.intent.name==='motion_render'||c.intent.name==='motion_extract_frame'){
      const submitted=c.result.data as {jobId:string;task:AssistantToolsJobView|null;waitResult:{tasks:AssistantToolsJobView[]}|null};
      ownedMotions.add(submitted.jobId);if(submitted.task)recovered(submitted.task);for(const task of submitted.waitResult?.tasks??[])recovered(task);
      const l=c.result.location as {nodeId?:string;resultVersionId?:string|null;assetId?:string|null}|null;if(l?.nodeId&&l.resultVersionId&&!results.has(l.nodeId))results.set(l.nodeId,{nodeId:l.nodeId,resultId:l.resultVersionId,assetId:l.assetId??null,created:true,title:titles.get(l.nodeId)??'动效输出'});
      continue;
    }
    if(c.intent.name==='timeline_create'||c.intent.name==='timeline_edit'){
      const saved=c.result.data as {nodeId?:string;title?:string;documentVersionId?:string;subtitleVersionId?:string;noChange?:boolean};
      if(saved.noChange||!saved.nodeId||!saved.documentVersionId||!saved.subtitleVersionId)continue;
      const old=results.get(saved.nodeId);results.set(saved.nodeId,{nodeId:saved.nodeId,resultId:null,assetId:null,created:old?.created||c.intent.name==='timeline_create',title:saved.title??old?.title??'时间线',timeline:{documentVersionId:saved.documentVersionId,subtitleVersionId:saved.subtitleVersionId}});continue;
    }
    if(c.intent.name==='timeline_render'){
      const submitted=c.result.data as {jobId?:string;nodeId?:string};if(submitted.jobId)ownedRenders.add(submitted.jobId);
      const l=c.result.location as {nodeId?:string;resultVersionId?:string|null;assetId?:string|null}|null;if(l?.nodeId&&l.resultVersionId){const old=results.get(l.nodeId);results.set(l.nodeId,{nodeId:l.nodeId,resultId:l.resultVersionId,assetId:l.assetId??null,created:old?.created??false,title:old?.title??titles.get(l.nodeId)??'时间线',...(old?.timeline?{timeline:old.timeline}:{})})}continue;
    }
    if(['media_edit','asset_import_url'].includes(c.intent.name)){
      const edited=c.result.data as AssistantToolsMediaEditData;
      if(edited.noChange)continue;
      if(edited.jobId)ownedEdits.add(edited.jobId);
      for(const output of edited.outputs){
        const old=results.get(output.nodeId);
        results.set(output.nodeId,{nodeId:output.nodeId,resultId:output.resultVersionId,assetId:output.assetId,created:old?.created||output.created,title:output.title});
      }
      continue;
    }
    const tasks=c.result.data as {task?:AssistantToolsJobView;tasks?:AssistantToolsJobView[]}|null;
    if(c.intent.name==='job_resume'&&tasks?.task&&['media_edit','asset_import'].includes(tasks.task.kind))ownedEdits.add(tasks.task.jobId);
    if(c.intent.name==='job_resume'&&tasks?.task?.kind==='timeline_render')ownedRenders.add(tasks.task.jobId);
    if(c.intent.name==='job_resume'&&tasks?.task?.kind==='motion_render')ownedMotions.add(tasks.task.jobId);
    if(['job_resume','job_get','await_jobs'].includes(c.intent.name)){if(tasks?.task)recovered(tasks.task);for(const task of tasks?.tasks??[])recovered(task);}
    if(!['node_create','motion_library_add','text_save','creation_submit','node_select_result'].includes(c.intent.name))continue;
    const l=c.result.location as {nodeId?:string;resultVersionId?:string|null;assetId?:string|null}|null;if(!l?.nodeId)continue;
    const old=results.get(l.nodeId);
    results.set(l.nodeId,{nodeId:l.nodeId,resultId:l.resultVersionId??old?.resultId??null,assetId:l.assetId??(l.resultVersionId&&l.resultVersionId!==old?.resultId?null:old?.assetId)??null,created:old?.created||['node_create','motion_library_add'].includes(c.intent.name),title:data?.node?.title??titles.get(l.nodeId)??old?.title??'创作节点'});
  }
  return [...results.values()];
}

/** Work saves never claim that the older published scene has changed. */
export function motionArtifactStatus(a:AgentArtifact,state:ProjectProjectState|null|undefined):string|null{
 if(!a.motion)return null;
 const node=state?.nodes.find(n=>n.id===a.nodeId);if(!node)return '节点已删除';
 const document=state?.editorDocuments.find(d=>d.ownerNodeId===a.nodeId&&d.kind==='motion');
 if(a.motion.published&&a.resultId&&node.currentResultVersionId!==a.resultId)return '正式版本已保留，当前未采用';
 if(a.motion.workingRevision!==null&&document?.revision!==a.motion.workingRevision)return '本次编辑已保存，当前动效已有后续修改';
 if(a.motion.published)return '正式版本已保存';
 return a.motion.dirty===null?'工作编辑已保存，请读取当前状态':a.motion.dirty?'工作草稿已保存，尚未发布':'工作草稿已保存，无未发布调整';
}


/** Document saves and rendered media are separate formal deliverables. */
export function timelineArtifactStatus(a:AgentArtifact,state:ProjectProjectState|null|undefined):string|null{
 const node=state?.nodes.find(n=>n.id===a.nodeId);if(!a.timeline&&node?.kind!=='timeline')return null;
 if(!node)return '节点已删除';
 const doc=state?.editorDocuments.find(d=>d.ownerNodeId===node.id&&d.kind==='timeline'),sub=state?.editorDocuments.find(d=>d.ownerNodeId===node.id&&d.kind==='subtitle');
 if(!a.resultId){
  const fixed=state?.documentVersions.find(d=>d.id===a.timeline?.documentVersionId),fixedSub=state?.documentVersions.find(d=>d.id===a.timeline?.subtitleVersionId);
  if(fixed&&fixedSub&&(fixed.documentRevision!==doc?.revision||fixedSub.documentRevision!==sub?.revision))return '本次编排已保存，当前编排已有后续修改';
  return node.currentResultVersionId?'编排已保存，已有成片需更新':'编排已保存，尚未导出';
 }
 const result=state?.resultVersions.find(r=>r.id===a.resultId),snapshot=state?.inputSnapshots.find(s=>s.id===result?.inputSnapshotId),config=snapshot?.configuration;
 if(node.currentResultVersionId!==a.resultId)return '成片已保留，当前未采用';
 if(config?.type==='timeline_render'&&(config.document.revision!==doc?.revision||config.subtitles[0]?.revision!==sub?.revision))return '成片已保留，当前编排已有后续修改';
 return '成片已导出';
}
