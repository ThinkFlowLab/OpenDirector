import type {ProjectProjectState,ProjectTimelineData,ProjectSubtitleData,CoreObjectVersion} from '@opendirector/contracts';
export function timelineRelations(state:ProjectProjectState){
  const edges:Array<{id:string;source:string;target:string;clipIds:string[];assetIds:string[]}>=[];
  const nodes=new Set(state.nodes.map(n=>n.id));
  for(const target of state.nodes){
    if(target.kind!=='timeline'||target.binding.role!=='editor')continue;
    const doc=state.editorDocuments.find(d=>d.id===target.binding.documentId&&d.kind==='timeline');if(!doc)continue;
    const data=doc.data as ProjectTimelineData,sub=state.editorDocuments.find(d=>d.kind==='subtitle'&&data.subtitleDocumentIds.includes(d.id));
    const clips=[...data.visualTrack.clips,...data.motionTrack.clips,...data.audioTracks.flatMap(t=>t.clips),...((sub?.data as ProjectSubtitleData|undefined)?.cues??[])];
    const groups=new Map<string,{clipIds:string[];assetIds:string[]}>();
    for(const clip of clips){if(!('source' in clip)||!clip.source||!nodes.has(clip.source.nodeId))continue;
      const group=groups.get(clip.source.nodeId)??{clipIds:[],assetIds:[]};group.clipIds.push(clip.id);
      if('asset' in clip&&clip.asset)group.assetIds.push(clip.asset.assetId);groups.set(clip.source.nodeId,group);
    }
    for(const [source,group] of groups)edges.push({id:`timeline:${target.id}:${source}`,source,target:target.id,...group});
  }
  return edges;
}
export function timelineVersions(state:ProjectProjectState,nodeId:string):CoreObjectVersion[]{
  const node=state.nodes.find(n=>n.id===nodeId);if(!node||node.kind!=='timeline'||node.binding.role!=='editor')return [];
  const doc=state.editorDocuments.find(d=>d.id===node.binding.documentId);if(!doc)return [];
  return [{objectType:'node',id:node.id,revision:node.revision},...state.editorDocuments.filter(d=>d.ownerNodeId===nodeId).map(d=>({objectType:'editor_document' as const,id:d.id,revision:d.revision}))];
}
