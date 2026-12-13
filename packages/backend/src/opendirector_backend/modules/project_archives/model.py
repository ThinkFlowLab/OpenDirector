"""Archive identity rules. Internal objects remain scoped by their new project.

No text, source code, AssetRef, model ID or immutable external provenance is
rewritten. The sole project-derived canvas-history identity is explicitly mapped.
"""
from copy import deepcopy
from uuid import UUID, uuid5, NAMESPACE_URL
from opendirector_contracts import ContractError
from ..jobs.inputs import snapshot_fingerprint
from ..jobs.rules import holds_resources

SCHEMA='urn:opendirector:contracts:v1:project-archive#/$defs/'

def require(ok,code,message):
    if not ok:raise ContractError(code,message)


def clone_document(document, project_id, name, registry):
    registry.catalog.validate(SCHEMA+'Document',document)
    original=document['state'];registry.validate(original)
    require(all(not holds_resources(j) for j in original['jobs']), 'PROJECT_ARCHIVE_UNSETTLED','工程仍有未结算任务，请先处理后再导出。')
    source=original['project']['id'];UUID(project_id)
    require(project_id!=source,'PROJECT_ARCHIVE_IDENTITY','导入须创建独立工程。')
    value=deepcopy(document);state=value['state']
    # Only schema-owned records and their embedded records carry projectId.
    # External importSource and librarySource describe the real original source.
    def owned(item):
        if isinstance(item,list):return [owned(v) for v in item]
        if not isinstance(item,dict):return item
        return {k:(project_id if k=='projectId' and v==source else deepcopy(v) if k in {'importSource','librarySource','archiveOrigin'} else owned(v)) for k,v in item.items()}
    for definition in registry.definitions():
        collection=definition['collection'];state[collection]=[owned(v) for v in state[collection]]
    state['project']={**state['project'],'id':project_id,'name':name,'archiveOrigin':dict(projectId=source,referenceNamespace=value['context'].get('referenceNamespace',source))};state['changeCursor']=0
    old_head=str(uuid5(NAMESPACE_URL,source+':canvas-history'));new_head=str(uuid5(NAMESPACE_URL,project_id+':canvas-history'))
    for h in state.get('historyStates',[]):
        require(h['id']==old_head,'PROJECT_ARCHIVE_HISTORY','画布历史身份不符。');h['id']=new_head
    for identity in value['identities']:
        if identity['id']==old_head:identity['id']=new_head
    value['history']=owned(value['history'])
    # Snapshot semantics normally survive namespace changes. Recompute the few
    # embedded project records, then update inspection reports' exact evidence.
    snapshots={s['id']:s for s in state['inputSnapshots']}
    for s in snapshots.values():s['inputFingerprint']=snapshot_fingerprint(s)
    historical_jobs(state, source)
    value['context'].setdefault('referenceNamespace',source)
    value['context']['sourceProjectId']=source
    registry.validate(state)
    return value


def historical_jobs(state, source=None):
    source=source or state['project']['id']
    snapshots={s['id']:s for s in state['inputSnapshots']}
    for j in state['jobs']:
        j['archiveOrigin']=j.get('archiveOrigin') or dict(projectId=source,jobId=j['id'])
        j.pop('executionId',None);j.pop('dispatch',None)
        if j.get('delivery'):j['delivery']['file']=None
        cp=j.get('checkpoint') or {}
        if cp.get('motionInspection'):cp['motionInspection']['inputFingerprint']=snapshots[j['inputSnapshotId']]['inputFingerprint']
        if j.get('delivery'):cp.pop('outputChecks',None)
