"""Read-only, attributable result history. Frozen inputs never become live config."""
from copy import deepcopy

from opendirector_contracts import ContractError
from ..assets.lifecycle import deletion_map
from .references import incoming, owned_spec
from .reference_queries import Resolver


class DetailReader:
    def __init__(self, state, publication):
        self.state,self.publication=state,publication
        self.nodes={n['id']:n for n in state['nodes']}
        self.results={r['id']:r for r in state['resultVersions']}
        self.assets={a['id']:a for a in state['assets']}
        self.deleted=deletion_map(state);self.checked={}

    def node_state(self, identity):
        node=self.nodes.get(identity)
        return 'deleted' if node is None else 'visible' if node['presentation']['visible'] else 'hidden'

    def availability(self, asset):
        if asset is None:return 'not_ready'
        identity=asset['id']
        if identity in self.deleted:return 'deleted'
        if identity not in self.checked:
            status='unavailable'
            if self.publication:
                try:
                    content=self.publication.open_content(self.state['project']['id'],identity)
                    try:status='available' if content.fingerprint==asset['fingerprint'] else 'corrupt'
                    finally:content.close()
                except ContractError as error:
                    statuses={'ASSET_DELETED':'deleted','ASSET_FILE_MISSING':'missing','ASSET_FILE_CORRUPT':'corrupt',
                              'ASSET_NOT_FOUND':'missing','INVALID_ASSET_PATH':'unavailable'}
                    if error.code not in statuses:raise
                    status=statuses[error.code]
                except OSError:status='unavailable'
            self.checked[identity]=status
        return self.checked[identity]

    def input(self, source, title, reference_id, result_id, role, order, asset_id, library=None):
        asset=self.assets.get(asset_id)
        return {'referenceId':reference_id,'sourceNodeId':source,'sourceTitle':title,'sourceNodeState':'library' if library else self.node_state(source),
                **({'sourceLibrary':{k:library[k] for k in ('libraryId','version')}} if library else {}),
                'resultVersionId':result_id,'role':role,'order':order,'asset':asset,'assetStatus':self.availability(asset)}

    def snapshot(self, result):
        if result['kind'] in {'uploaded','manual','referenced'}:return None,'not_applicable'
        snapshot=next((s for s in self.state['inputSnapshots'] if s['id']==result['inputSnapshotId']),None)
        job=next((j for j in self.state['jobs'] if j['id']==result['jobId']),None)
        if not snapshot or not job:return None,'unavailable'
        from ..media.results import is_frames,frame_node_id
        frame=job['kind']=='media_edit' and is_frames(snapshot) and result['nodeId']==frame_node_id(job['id'],result['outputIndex'])
        if (snapshot['jobKind']!={'generated':'generation','edited':'media_edit','rendered':'timeline_render'}[result['kind']]
                or not frame and (snapshot['targetNode']['nodeId']!=result['nodeId'] or job['targetNodeId']!=result['nodeId'])
                or job['inputSnapshotId']!=snapshot['id'] or job['operationId']!=snapshot['operationId']
                or job['kind']!=snapshot['jobKind'] or snapshot['configuration']['type']!=snapshot['jobKind']
                or not any(o['resultVersionId']==result['id'] and o['asset']==result['asset']
                           and o['outputIndex']==result['outputIndex'] for o in job['outputs'])):
            return None,'unavailable'
        if result['kind']=='generated' and Resolver(self.state,self.publication).evidence(result) is None:return None,'unavailable'
        return snapshot,'recorded'


def prompt_identity(spec, references):
    return [('text',part['text']) if part['type']=='text' else ('motion_library',part['libraryId'],part['version']) if part['type']=='motion_library' else ('reference',references.get(part['referenceId'],('unresolved',part['referenceId'])))
            for part in spec['promptParts']]


def details(state, payload, publication):
    reader=DetailReader(state,publication)
    result=reader.results.get(payload['resultVersionId'])
    if result is None or result['nodeId']!=payload['nodeId']:raise ContractError('NOT_FOUND','版本不存在于该节点。')
    node=reader.nodes.get(result['nodeId']);asset=reader.assets[result['asset']['assetId']]
    spec=owned_spec(state,node) if node else None;refs=incoming(state,spec)
    snapshot,evidence=reader.snapshot(result)
    historical=[]
    if snapshot:
        for item in snapshot['resolvedInputs']:
            trace=item['sourceTrace']
            historical.append(reader.input(trace['nodeId'],trace['title'],item['referenceId'],trace['resultVersionId'],item['role'],item['order'],item['asset']['assetId'],trace.get('library')))
    current=[];resolver=Resolver(state,publication)
    for ref in refs:
        source=reader.nodes.get(ref['sourceNodeId']);selected=reader.results.get(source['currentResultVersionId']) if source else None
        item=reader.input(ref['sourceNodeId'],source['title'] if source else '来源节点已删除',ref['id'],selected['id'] if selected else None,
                          ref['role'],ref['order'],selected['asset']['assetId'] if selected else None)
        if item['assetStatus']=='available' and item['asset']['kind']=='text':
            _fact,issue=resolver.source(ref)
            if issue=='INPUT_NOT_READY':item['assetStatus']='not_ready'
        current.append(item)
    if spec and spec['kind']=='motion':
        from ..motion_library.bindings import library_parts,input_asset_id
        for selection in library_parts(spec['promptParts']):
            aid=input_asset_id(state['project'].get('archiveOrigin',{}).get('referenceNamespace',state['project']['id']),selection);asset=reader.assets.get(aid)
            title=asset['name'].removesuffix('.motion.json') if asset else '动效库参考'
            current.append(reader.input(None,title,None,None,'reference',len(current),aid,selection))
            for ref in (asset or {}).get('metadata',{}).get('dependencies',[]):
                current.append(reader.input(None,title,None,None,'motion.resource',len(current),ref['assetId'],selection))
    comparison={'state':'not_applicable' if evidence=='not_applicable' else 'unavailable','changedFields':[],'inputs':[]}
    if snapshot and snapshot['configuration']['type']=='generation' and spec:
        old_spec=snapshot['configuration']['spec'];changed=[]
        old_tokens={i['referenceId']:(i['sourceNodeId'],i['role']) for i in historical if i['referenceId']}
        new_tokens={i['referenceId']:(i['sourceNodeId'],i['role']) for i in current}
        if prompt_identity(old_spec,old_tokens)!=prompt_identity(spec,new_tokens):changed.append('prompt')
        if old_spec['modelBinding']!=spec['modelBinding']:changed.append('model')
        if old_spec['parameters']!=spec['parameters'] or old_spec['parameterSchemaKey']!=spec['parameterSchemaKey']:changed.append('parameters')
        def input_key(i):
            library=i.get('sourceLibrary')
            return ((library['libraryId'],library['version'],(i['asset'] or {}).get('id')) if library else i['sourceNodeId'],i['role'])
        old={input_key(i):i for i in historical};new={input_key(i):i for i in current}
        rows=[]
        for key in dict.fromkeys([*old,*new]):
            a,b=old.get(key),new.get(key)
            if a is None:status='added'
            elif b is None:status='removed'
            elif a['asset'] is None or b['asset'] is None:status='unavailable'
            elif (a['asset']['id'],a['asset']['fingerprint'])!=(b['asset']['id'],b['asset']['fingerprint']):status='changed'
            elif a['assetStatus']!='available' or b['assetStatus']!='available':status='unavailable'
            else:status='matched'
            source=a or b
            rows.append({'sourceNodeId':source['sourceNodeId'],**({'sourceLibrary':source['sourceLibrary']} if 'sourceLibrary' in source else {}),
                         'role':key[1],'historical':a,'current':b,'state':status})
        # Addition order is presentation-only and does not invalidate evidence.
        if any(row['state'] in {'added','removed','changed'} or row['historical'] and row['current'] and
               ((row['historical']['asset'] or {}).get('id')!=(row['current']['asset'] or {}).get('id')) for row in rows):changed.append('references')
        comparison={'state':'changed' if changed else 'unavailable' if any(row['state']=='unavailable' for row in rows) else 'matched',
                    'changedFields':changed,'inputs':rows}
    availability=reader.availability(asset)
    current_result=node['currentResultVersionId'] if node else None
    reason='NODE_DELETED' if node is None else 'NODE_LOCKED' if node['locked'] else {
        'deleted':'ASSET_DELETED','missing':'ASSET_FILE_MISSING','corrupt':'ASSET_FILE_CORRUPT','unavailable':'ASSET_UNAVAILABLE'}.get(availability)
    if reason is None and current_result==result['id']:reason='ALREADY_CURRENT'
    origin=asset['provenance']['originNode'];source=reader.nodes.get(origin['nodeId'])
    return deepcopy({'nodeId':result['nodeId'],'result':result,'asset':asset,'assetStatus':availability,
        'isCurrent':current_result==result['id'],'isLatest':result['sequence']==max(r['sequence'] for r in state['resultVersions'] if r['nodeId']==result['nodeId']),
        'origin':{'nodeId':origin['nodeId'],'titleAtCreation':origin['titleAtCreation'],'currentTitle':source['title'] if source else None,'state':reader.node_state(origin['nodeId'])},
        'snapshot':snapshot,'evidenceState':evidence,'historicalInputs':historical,'current':{'node':node,'spec':spec,'references':refs},
        'comparison':comparison,'canAdopt':reason is None,'adoptionReason':reason})
