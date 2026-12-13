"""Shared local-render delivery identities, placeholders and independent products."""
from copy import deepcopy
from ..projects.service import utc_now
from ..projects.records import ProjectView
from ..canvas.naming import NodeNames
from ..assistant.placement import position
from .results import identity
from .rules import adoption_reasons


def delivery(snapshot):
    config=snapshot['configuration']
    return config['delivery'] if config['type']=='timeline_render' else config['output']['delivery']


def video_node_id(job_id,kind='motion_render'):
    return identity(job_id,('timeline' if kind=='timeline_render' else 'motion')+'-video-node/0')


def output_dimensions(snapshot):
    config=snapshot['configuration']
    return config['document']['data']['output'] if config['type']=='timeline_render' else config['output']


def output_node(state,types,kind,nid,source_id,dimensions,now,*,result_id=None):
    profile=types.get(kind);placement=deepcopy(profile);scale=profile.get('sizing',{}).get('displayScale',.4)
    size={'width':dimensions['width']*scale,'height':dimensions['height']*scale}
    placement.setdefault('sizing',{})['initialSize']=size
    location=position(state,placement,source_id if any(n['id']==source_id for n in state['nodes']) else None)
    return {'id':nid,'projectId':state['project']['id'],'schemaVersion':2,'revision':1,'createdAt':now,'updatedAt':now,
        'kind':kind,'title':NodeNames(state['nodes']).take(profile),
        'presentation':{**location,**size,'initialSize':size,'zIndex':0,'groupId':None,'visible':True},
        'locked':False,'binding':{'role':'material' if result_id else 'empty','generationSpecId':None},
        'currentResultVersionId':result_id,'selectionRevision':1 if result_id else 0,'runEpoch':0}


def reference_video(tx,projects,job,snapshot,source_result):
    """Keep timeline history and give its independent node the same formal Asset."""
    state=tx.snapshot();nid=job['outputNodeId'];now=utc_now()
    existing=next((n for n in state['nodes'] if n['id']==nid),None)
    result={**source_result,'id':identity(job['id'],'video-reference/0'),'nodeId':nid,
        'sequence':max((r['sequence'] for r in state['resultVersions'] if r['nodeId']==nid),default=0)+1,
        'kind':'referenced','jobId':None,'inputSnapshotId':None,'outputIndex':None,'sourceResultVersionId':source_result['id']}
    tx.insert('resultVersions',result)
    guard={'targetNode':{'nodeId':nid,'kind':'video'},'inputFingerprint':snapshot['inputFingerprint'],
        'adoptionGuard':{'selectionRevision':0,'runEpoch':0,'configurationVersions':[]}}
    reasons=adoption_reasons(guard,existing,configuration_versions=[],input_fingerprint=snapshot['inputFingerprint'])
    selection=existing['selectionRevision'] if existing else 0
    if not reasons:
        node={**existing,'revision':existing['revision']+1,'updatedAt':now,'currentResultVersionId':result['id'],
            'selectionRevision':selection+1,'binding':{'role':'material','generationSpecId':None}}
        node=projects.store.registry.normalize_record('nodes',node,ProjectView(tx.snapshot()))
        tx.update('nodes',node,existing['revision'])
    tx.insert('adoptionRecords',{'id':identity(job['id'],'video-reference-adoption/0'),'projectId':job['projectId'],
        'schemaVersion':1,'createdAt':now,'nodeId':nid,'operationId':job['operationId'],'jobId':None,
        'resultVersionId':result['id'],'mode':'auto','outcome':'retained' if reasons else 'adopted',
        'previousResultVersionId':existing['currentResultVersionId'] if existing else None,
        'selectionRevisionBefore':selection,'selectionRevisionAfter':selection+int(not reasons),'reasons':reasons})
