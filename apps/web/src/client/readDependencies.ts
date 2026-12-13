import type {ProjectProjectState} from '@opendirector/contracts';

export function searchDependency(state:ProjectProjectState){
  return JSON.stringify([state.nodes.map(n=>[n.id,n.kind,n.title,n.presentation.visible,n.currentResultVersionId]),
    state.assetDeletions.map(d=>d.assetId)]);
}
export function referenceDependency(state:ProjectProjectState,target?:string){
  const specs=state.generationSpecs.filter(s=>!target||s.ownerNodeId===target),ids=new Set(specs.map(s=>s.id));
  const references=state.references.filter(r=>ids.has(r.targetSpecId));
  return JSON.stringify([specs,references,state.nodes.map(n=>[n.id,n.kind,n.title,n.binding,n.locked,n.presentation.visible,n.currentResultVersionId]),
    state.assetDeletions.map(d=>d.assetId)]);
}
export function configurationDependency(state:ProjectProjectState,id:string){
  return JSON.stringify([state.nodes.find(n=>n.id===id)?.revision,referenceDependency(state,id)]);
}
export function referenceStatusDependency(state:ProjectProjectState,target:string){
  const spec=state.generationSpecs.find(s=>s.ownerNodeId===target),references=state.references.filter(r=>r.targetSpecId===spec?.id);
  const ids=new Set([target,...references.map(r=>r.sourceNodeId)]);
  return JSON.stringify([spec,references,state.nodes.filter(n=>ids.has(n.id)).map(n=>
    [n.id,n.kind,n.binding,n.locked,n.presentation.visible,n.currentResultVersionId]),state.assetDeletions.map(d=>d.assetId)]);
}
