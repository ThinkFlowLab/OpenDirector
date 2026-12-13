from ..projects.records import Dependency,RecordAdapter,fixed_asset


def asset_dependencies(record,view):
    provenance=record['provenance']
    yield Dependency('nodes',provenance['originNode']['nodeId'],'provenance.originNode',False,'provenance')
    for key,collection in [('jobId','jobs'),('inputSnapshotId','inputSnapshots')]:
        if provenance[key]:yield Dependency(collection,provenance[key],'provenance.'+key,usage='history')
    for i,source in enumerate(provenance['sourceAssets']):
        yield fixed_asset(source,f'provenance.sourceAssets/{i}','provenance')
    if record['kind']=='motion':
        for i,source in enumerate(record['metadata']['dependencies']):
            yield fixed_asset(source,f'metadata.dependencies/{i}','history')


def validate_asset(record,view):
    view.require(record['storageKey']=='assets/'+record['id'],'INVALID_ASSET_PATH',record['id'])
    view.require(all(r['assetId']!=record['id'] for r in record['provenance']['sourceAssets']),
                 'ASSET_SELF_REFERENCE',record['id'])
    network=record['provenance'].get('networkSource')
    if network:
        job=view.get('jobs',record['provenance']['jobId'])
        view.require(job['kind']=='asset_import' and network['fingerprint']==record['fingerprint'] and network==(job['checkpoint'] or {}).get('download',{}).get('source'),'NETWORK_SOURCE_MISMATCH',record['id'])
    imported=record['provenance'].get('importSource')
    if imported and imported.get('networkSource'):
        view.require(imported['networkSource']['fingerprint']==record['fingerprint'],'NETWORK_SOURCE_MISMATCH',record['id'])
    if imported:
        view.require(imported['projectId']!=record['projectId'] and imported['fingerprint']==record['fingerprint'],
                     'IMPORT_SOURCE_MISMATCH',record['id'])


def result_dependencies(record,view):
    yield Dependency('nodes',record['nodeId'],'nodeId',False,'history')
    yield fixed_asset(record['asset'],'asset','history')
    for key,collection in [('jobId','jobs'),('inputSnapshotId','inputSnapshots'),('sourceResultVersionId','resultVersions')]:
        if record[key]:yield Dependency(collection,record[key],key,usage='history')


def validate_result(record,view):
    asset=view.get('assets',record['asset']['assetId'])
    frames=False;motion_video=False
    if record['jobId']:
        job=view.get('jobs',record['jobId']);snapshot=view.get('inputSnapshots',job['inputSnapshotId']) if job['inputSnapshotId'] else None
        from ..media.results import is_frames,frame_node_id
        frames=job['kind']=='media_edit' and is_frames(snapshot) and record['nodeId']==frame_node_id(job['id'],record['outputIndex']) and record['asset']['kind']=='image'
        if job['kind']=='motion_render':
            from ..motion.results import is_video_output
            motion_video=is_video_output(job,snapshot,record)
            view.require(motion_video,'MOTION_RENDER_OUTPUT_MISMATCH',record['id'])
    if record['kind']=='referenced':
        if record['sourceResultVersionId']:
            source=view.get('resultVersions',record['sourceResultVersionId'])
            view.require(source['asset']==record['asset'],'RESULT_SOURCE_MISMATCH',record['id'])
    else:
        view.require(asset['provenance']['originNode']['nodeId']==(job['targetNodeId'] if frames or motion_video else record['nodeId']),'RESULT_ORIGIN_MISMATCH',record['id'])
    node=view.maps['nodes'].get(record['nodeId'])
    # A retained immutable version may belong to a mode used before an undo.
    # Compatibility constrains the active selection, not all historical results.
    if node and node['currentResultVersionId']==record['id']:
        role=node['binding']['role']
        view.require(role!='material' or record['kind'] not in ['generated','manual'],'RESULT_MODE_MISMATCH',record['id'])
        view.require(role!='generation' or record['kind'] not in ['uploaded','manual'],'RESULT_MODE_MISMATCH',record['id'])
    if record['kind'] in ['generated','edited','rendered']:
        view.require(bool(record['jobId'] and record['inputSnapshotId']),'RESULT_EVIDENCE_MISSING',record['id'])
    if record['jobId']:
        job=view.get('jobs',record['jobId'])
        view.require((job['targetNodeId']==record['nodeId'] or frames or motion_video or job['kind']=='asset_import' and any(o['resultVersionId']==record['id'] for o in job['outputs'])) and job['inputSnapshotId']==record['inputSnapshotId'],
                     'RESULT_JOB_MISMATCH',record['id'])
    matching=[r for r in view.maps['resultVersions'].values() if r['nodeId']==record['nodeId'] and r['sequence']==record['sequence']]
    view.require(len(matching)==1,'DUPLICATE_RESULT_SEQUENCE',record['id'])


def adoption_dependencies(record,view):
    yield Dependency('nodes',record['nodeId'],'nodeId',False,'history')
    if record['resultVersionId']:yield Dependency('resultVersions',record['resultVersionId'],'resultVersionId',usage='history')
    if record['previousResultVersionId']:
        yield Dependency('resultVersions',record['previousResultVersionId'],'previousResultVersionId',usage='history')
    if record['jobId']:yield Dependency('jobs',record['jobId'],'jobId',usage='history')


def validate_adoption(record,view):
    for key in ['resultVersionId','previousResultVersionId']:
        if record[key]:
            view.require(view.get('resultVersions',record[key])['nodeId']==record['nodeId'],'ADOPTION_OWNER_MISMATCH',record['id'])
    delta=record['selectionRevisionAfter']-record['selectionRevisionBefore']
    view.require(delta==(1 if record['outcome']=='adopted' else 0),'ADOPTION_COUNTER_MISMATCH',record['id'])
    view.require(bool(record['reasons'])==(record['outcome']=='retained'),'ADOPTION_REASON_MISMATCH',record['id'])


def storage_adapters():
    def deletion_dependencies(record,view):
        yield Dependency('assets',record['assetId'],'assetId',usage='deletion')
    def validate_deletion(record,view):
        view.require(sum(r['assetId']==record['assetId'] for r in view.maps['assetDeletions'].values())==1,'DUPLICATE_ASSET_DELETION',record['assetId'])
    return {'assets':RecordAdapter(asset_dependencies,validate_asset),
            'assetDeletions':RecordAdapter(deletion_dependencies,validate_deletion),
            'resultVersions':RecordAdapter(result_dependencies,validate_result),
            'adoptionRecords':RecordAdapter(adoption_dependencies,validate_adoption)}
