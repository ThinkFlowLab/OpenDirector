"""Registered fixed dependencies, current selections and live node references."""
from ..jobs.rules import holds_resources

def index(state,registry):
    nodes={n['id']:n for n in state['nodes']};results={r['id']:r for r in state['resultVersions']}
    assets={a['id']:a for a in state['assets']};specs={s['id']:s for s in state['generationSpecs']}
    edges=registry.validate(state);by_source={};rows={a:[] for a in assets}
    def node_fields(nid):
        node=nodes.get(nid)
        return {'nodeId':nid,'nodeTitle':node['title'] if node else None,'nodeState':'deleted' if node is None else 'visible' if node['presentation']['visible'] else 'hidden'}
    for node in nodes.values():
        result=results.get(node['currentResultVersionId'])
        if result:rows[result['asset']['assetId']].append({'type':'current_node',**node_fields(node['id']),'resultVersionId':result['id'],'sequence':result['sequence']})
    for result in results.values():
        fields=node_fields(result['nodeId']);asset=assets[result['asset']['assetId']]
        if fields['nodeTitle'] is None and result['nodeId']==asset['provenance']['originNode']['nodeId']:fields['nodeTitle']=asset['provenance']['originNode']['titleAtCreation']
        rows[asset['id']].append({'type':'result_version',**fields,'resultVersionId':result['id'],'sequence':result['sequence']})
    for collection,identity,dependency in edges:
        by_source.setdefault((collection,identity),[]).append(dependency)
        if dependency.target_collection!='assets' or collection in {'resultVersions','assetDeletions'}:continue
        record=next(r for r in state[collection] if r['id']==identity)
        nid=record.get('nodeId') or record.get('ownerNodeId') or record.get('targetNode',{}).get('nodeId') or record.get('provenance',{}).get('originNode',{}).get('nodeId')
        jobs=[j['id'] for j in state['jobs'] if j['id']==identity and collection=='jobs' or j['inputSnapshotId']==identity and collection=='inputSnapshots']
        rows[dependency.target_id].append({'type':'dependency','collection':collection,'objectId':identity,'field':dependency.field,'usage':dependency.usage,'nodeId':nid,'jobIds':sorted(jobs)})
    for ref in state['references']:
        source=nodes.get(ref['sourceNodeId']);result=results.get(source['currentResultVersionId']) if source else None
        if result:rows[result['asset']['assetId']].append({'type':'dependency','collection':'references','objectId':ref['id'],'field':'sourceNodeId','usage':'current','nodeId':specs[ref['targetSpecId']]['ownerNodeId'],'jobIds':[]})
    def input_assets(collection,identity,seen):
        if (collection,identity) in seen:return set()
        seen.add((collection,identity));found=set()
        for dep in by_source.get((collection,identity),[]):
            if dep.target_collection=='assets':found.add(dep.target_id)
            elif dep.required and dep.target_collection not in {'nodes','jobs','generationSpecs','references','groups','adoptionRecords','assetDeletions'}:
                found.update(input_assets(dep.target_collection,dep.target_id,seen))
        return found
    active={a:[] for a in assets}
    for job in state['jobs']:
        if not holds_resources(job):continue
        for aid in input_assets('jobs',job['id'],set()):active.setdefault(aid,[]).append(job['id'])
    return rows,active


def usage_key(row):
    return row['type']+'|'+(row['nodeId'] or '')+'|'+row['resultVersionId'] if row['type']!='dependency' else 'dependency|'+row['collection']+'|'+row['objectId']+'|'+row['field']
