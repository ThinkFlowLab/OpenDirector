from ..projects.records import Dependency,RecordAdapter,fixed_asset
from .rules import validate_record,validate_update
from .inputs import snapshot_fingerprint


def adapters(documents):
    def snapshot_dependencies(record,view):
        yield Dependency('nodes',record['targetNode']['nodeId'],'targetNode',False,'history')
        for index,resolved in enumerate(record['resolvedInputs']):
            yield fixed_asset(resolved['asset'],f'resolvedInputs/{index}','history')
            trace=resolved['sourceTrace']
            if trace['nodeId'] is not None:
                yield Dependency('nodes',trace['nodeId'],f'resolvedInputs/{index}/sourceTrace',False,'history')
            if trace['resultVersionId']:
                yield Dependency('resultVersions',trace['resultVersionId'],f'resolvedInputs/{index}/sourceTrace/resultVersionId',usage='history')
        config=record['configuration']
        if config['type']=='generation' and 'motionGeneration' in config:
            motion=config['motionGeneration']
            if motion.get('recovery'):
                yield Dependency('jobs',motion['recovery']['sourceJobId'],
                                 'configuration/motionGeneration/recovery/sourceJobId',usage='history')
            for index,asset in enumerate(motion['resources']):
                yield fixed_asset(asset,f'configuration/motionGeneration/resources/{index}','history')
            if motion['base']:
                yield fixed_asset(motion['base']['asset'],'configuration/motionGeneration/base/asset','history')
                yield Dependency('resultVersions',motion['base']['resultVersionId'],
                                 'configuration/motionGeneration/base/resultVersionId',usage='history')
        if config['type']=='motion_inspect':
            source=config['source']
            if source.get('resultVersionId'):
                yield Dependency('resultVersions',source['resultVersionId'],'configuration/source/resultVersionId',usage='history')
            if source.get('sourceJobId'):
                yield Dependency('jobs',source['sourceJobId'],'configuration/source/sourceJobId',usage='history')
        if config['type'] not in {'generation','motion_render','motion_inspect'} and 'operation' not in config:
            for doc in [config['document'],*config.get('subtitles',[])]:
                yield from documents.dependencies(doc,view,True)
    def validate_snapshot(record,view):
        view.require(record['jobKind']==record['configuration']['type'],'SNAPSHOT_KIND_MISMATCH',record['id'])
        view.require(record['inputFingerprint']==snapshot_fingerprint(record),'INPUT_FINGERPRINT_MISMATCH',record['id'])
        if record['configuration']['type']=='generation':
            spec=record['configuration']['spec']
            pinned=record['configuration'].get('inputResults',{})
            rows={r['referenceId']:r for r in record['resolvedInputs'] if r.get('referenceId')}
            view.require(all(key in rows and rows[key]['sourceTrace']['resultVersionId']==rid for key,rid in pinned.items()),
                         'SNAPSHOT_RESULT_MISMATCH',record['id'])
            view.require(spec['ownerNodeId']==record['targetNode']['nodeId'] and spec['kind']==record['targetNode']['kind']
                         and spec['projectId']==record['projectId'],'SNAPSHOT_CONFIGURATION_MISMATCH',record['id'])
            model=record['configuration']['model'];binding=model.get('settingsBinding')
            if spec['kind']=='motion':
                from ..motion.generation_contract import validate_configuration
                config=record['configuration']['motionGeneration']
                validate_configuration(config,spec['parameters'])
                doc=config['workingDocument']
                current_doc=view.maps.get('editorDocuments',{}).get(doc['id'])
                current_node=view.maps.get('nodes',{}).get(record['targetNode']['nodeId'])
                view.require(current_node is None or current_node['binding'].get('documentId')==doc['id'],
                             'MOTION_GENERATION_BASELINE',record['id'])
                # Historical snapshots survive deletion of their canvas node and
                # working document, just like the existing generation spec trace.
                view.require(current_doc is None or current_doc['ownerNodeId']==record['targetNode']['nodeId'],
                             'MOTION_GENERATION_BASELINE',record['id'])
                view.require(any(v=={'objectType':'editor_document',**doc} for v in record['adoptionGuard']['configurationVersions']),
                             'MOTION_GENERATION_BASELINE',record['id'])
                if config['base']:
                    result=view.get('resultVersions',config['base']['resultVersionId'])
                    view.require(result['asset']==config['base']['asset'] and result['nodeId']==record['targetNode']['nodeId']
                                 and result['asset']['kind']=='motion','MOTION_GENERATION_BASELINE',record['id'])
                    view.require(any(r['asset']==result['asset'] and r['sourceTrace']['nodeId']==record['targetNode']['nodeId']
                                     and r['sourceTrace']['resultVersionId']==result['id'] for r in record['resolvedInputs']),
                                 'MOTION_GENERATION_BASELINE',record['id'])
                images={r['asset']['assetId']:r['asset'] for r in record['resolvedInputs'] if r['asset']['kind']=='image'}
                view.require(images=={a['assetId']:a for a in config['resources']},'MOTION_GENERATION_RESOURCES',record['id'])
            motion_rows=[r for r in record['resolvedInputs'] if r['asset']['kind']=='motion']
            refs={r['asset']['assetId']:r['asset'] for r in record['resolvedInputs']}
            view.require(all(refs.get(a['assetId'])==a for r in motion_rows for a in r['metadata']['dependencies']),
                         'MOTION_GENERATION_RESOURCES',record['id'])
            if binding:
                view.require(spec['modelBinding'] is not None and binding['modelConfigId']==spec['modelBinding']['modelConfigId']
                    and model['modelId']==spec['modelBinding']['modelId'] and model['capabilityKey']==spec['modelBinding']['capabilityKey'],
                    'SNAPSHOT_MODEL_MISMATCH',record['id'])
        elif record['configuration']['type']=='motion_inspect':
            from ..motion.program import compile_program
            config=record['configuration'];program=compile_program(config['bundle'])
            view.require(program['sourceFingerprint']==config['source']['sourceFingerprint'],'MOTION_INSPECTION_SOURCE',record['id'])
        elif record['configuration']['type']=='media_edit' and 'operation' in record['configuration']:
            from ..media.operations import validate_operation
            config=record['configuration'];rows=record['resolvedInputs']
            view.require(len(rows)==1 and rows[0]['sourceTrace']['nodeId']==record['targetNode']['nodeId']
                         and rows[0]['sourceTrace']['resultVersionId']==config['sourceResultVersionId'],
                         'EDIT_SOURCE_MISMATCH',record['id'])
            validate_operation(rows[0]['asset']['kind'],rows[0]['metadata'],config['operation'])
        elif record['configuration']['type']=='timeline_render':
            from ..timeline.storage import validate_snapshot
            validate_snapshot(record,view)
        elif record['configuration']['type']=='motion_render':
            config=record['configuration']
            sources=[r for r in record['resolvedInputs'] if r['role']=='motion.source']
            view.require(len(sources)==1,'MOTION_RENDER_SOURCE_MISMATCH',record['id'])
            source=sources[0]
            view.require(record['targetNode']['kind']=='motion' and source['asset']['kind']=='motion'
                         and source['sourceTrace']['nodeId']==record['targetNode']['nodeId']
                         and source['sourceTrace']['resultVersionId']==config['sourceResultVersionId']
                         and source['metadata']['rendererVersion']==config['rendererVersion'],
                         'MOTION_RENDER_SOURCE_MISMATCH',record['id'])
            dependencies={r['asset']['assetId']:r['asset'] for r in record['resolvedInputs'] if r['role']=='motion.resource'}
            view.require(len(record['resolvedInputs'])==1+len(dependencies)
                         and dependencies=={r['assetId']:r for r in source['metadata']['dependencies']},
                         'MOTION_RENDER_DEPENDENCIES',record['id'])
            if 'output' in config:
                from ..motion.render import validate_output
                validate_output(config['output'],{**source['metadata'],'duration':source['metadata']['duration']['ticks']})
        for resolved in record['resolvedInputs']:
            view.require(view.get('assets',resolved['asset']['assetId'])['metadata']==resolved['metadata'],
                         'SNAPSHOT_MEDIA_FACTS_MISMATCH',record['id'])
            result=resolved['sourceTrace']['resultVersionId']
            if result:
                source=view.get('resultVersions',result)
                view.require(source['asset']==resolved['asset'] and source['nodeId']==resolved['sourceTrace']['nodeId'],
                             'SNAPSHOT_RESULT_MISMATCH',record['id'])
    def job_dependencies(record,view):
        if record['kind']=='task_plan':
            from .plans import dependencies
            yield from dependencies(record,view)
        if record['targetNodeId']:yield Dependency('nodes',record['targetNodeId'],'targetNodeId',False,'history')
        if record.get('outputNodeId'):yield Dependency('nodes',record['outputNodeId'],'outputNodeId',False,'history')
        if record['inputSnapshotId']:yield Dependency('inputSnapshots',record['inputSnapshotId'],'inputSnapshotId',usage='history')
        if record.get('retryOfJobId'):
            yield Dependency('jobs',record['retryOfJobId'],'retryOfJobId',usage='history')
        for output in record['outputs']:
            yield fixed_asset(output['asset'],'outputs/'+str(output['outputIndex']),'history')
            yield Dependency('resultVersions',output['resultVersionId'],'outputs/resultVersionId',usage='history')
    def validate_job(record,view):
        validate_record(record)
        if record.get('archiveOrigin'):
            view.require(record['status'] in {'succeeded','failed','cancelled'} and not record.get('executionId') and not record.get('dispatch') and not (record.get('delivery') or {}).get('file'),'JOB_ARCHIVED_STATE',record['id'])
        if record['kind']=='task_plan':
            from .plans import validate_job
            validate_job(record,view);return
        if record['kind']=='asset_import':
            from ..downloads.records import validate_job
            validate_job(record,view);return
        snapshot=view.get('inputSnapshots',record['inputSnapshotId'])
        view.require(snapshot['operationId']==record['operationId'] and snapshot['targetNode']['nodeId']==record['targetNodeId']
                     and snapshot['jobKind']==record['kind'],
                     'JOB_INPUT_MISMATCH',record['id'])
        from .render_products import delivery,video_node_id
        local_render=record['kind'] in {'motion_render','timeline_render'}
        download=local_render and delivery(snapshot)=='download'
        view.require(('delivery' in record)==download,'JOB_DELIVERY_MISMATCH',record['id'])
        if record.get('outputNodeId'):
            view.require(local_render and delivery(snapshot)=='video_node'
                         and record['outputNodeId']==video_node_id(record['id'],record['kind']),'JOB_OUTPUT_TARGET_MISMATCH',record['id'])
        if record['kind']=='timeline_render':
            view.require(('outputNodeId' in record)==(delivery(snapshot)=='video_node'),'JOB_OUTPUT_TARGET_MISMATCH',record['id'])
        file=record.get('delivery',{}).get('file')
        if download:
            view.require(not record['outputs'],'JOB_DELIVERY_MISMATCH',record['id'])
            if file:
                from .results import identity
                view.require(file['id']==identity(record['id'],'download/0'),'JOB_DELIVERY_MISMATCH',record['id'])
        previous=record.get('retryOfJobId');seen={record['id']}
        while previous:
            view.require(previous not in seen,'JOB_RETRY_CYCLE',record['id']);seen.add(previous)
            parent=view.get('jobs',previous)
            view.require(parent['targetNodeId']==record['targetNodeId'] and parent['kind']==record['kind']
                         and parent['operationId']!=record['operationId'],'JOB_RETRY_MISMATCH',record['id'])
            previous=parent.get('retryOfJobId')
        indices=set()
        for output in record['outputs']:
            view.require(output['outputIndex'] not in indices,'DUPLICATE_OUTPUT_SLOT',record['id']);indices.add(output['outputIndex'])
            result=view.get('resultVersions',output['resultVersionId'])
            if record['kind']=='motion_render':
                from ..motion.results import is_video_output
                view.require(is_video_output(record,snapshot,result),'MOTION_RENDER_OUTPUT_MISMATCH',record['id'])
            view.require(result['jobId']==record['id'] and result['outputIndex']==output['outputIndex'] and result['asset']==output['asset'],
                         'JOB_OUTPUT_MISMATCH',record['id'])
        checkpoint=record['checkpoint'] or {}
        if record['kind']=='motion_inspect':
            report=checkpoint.get('motionInspection')
            view.require(record['status']!='succeeded' or report is not None,'MOTION_INSPECTION_MISSING',record['id'])
            if report:
                config=snapshot['configuration']
                view.require(report['inputFingerprint']==snapshot['inputFingerprint'] and report['source']==config['source']
                             and report['frames']==config['frames'],'MOTION_INSPECTION_SOURCE',record['id'])
        if 'motionGeneration' in checkpoint:
            from ..motion.generation_contract import validate_checkpoint
            config=snapshot['configuration']
            view.require(record['kind']=='generation' and config['spec']['kind']=='motion',
                         'MOTION_GENERATION_CHECKPOINT',record['id'])
            validate_checkpoint(checkpoint['motionGeneration'],config['motionGeneration'])
        checks=checkpoint.get('outputChecks',[]);checked=set();manifests=set()
        outputs={o['outputIndex']:o for o in record['outputs']}
        for check in checks:
            view.require(check['outputIndex'] not in checked and check['manifestId'] not in manifests,
                         'DUPLICATE_OUTPUT_CHECK',record['id'])
            checked.add(check['outputIndex']);manifests.add(check['manifestId'])
            output=outputs.get(check['outputIndex'])
            view.require((bool(file) and file['fingerprint']==check['fingerprint'] and check['outputIndex']==0) if download and check['status']=='passed' else (output is not None and output['asset']['fingerprint']==check['fingerprint']
                          and output['technicalCheck']['status']=='passed') if check['status']=='passed' else output is None,
                         'JOB_OUTPUT_CHECK_MISMATCH',record['id'])
        if record['status']=='succeeded':
            if download:
                archived=record.get('archiveOrigin') is not None
                view.require((file is None and not checks) if archived else (file is not None and len(checks)==1),'JOB_DELIVERY_MISMATCH',record['id'])
            view.require(all(c['status']=='passed' for c in checks),'JOB_OUTPUT_VALIDATION_FAILED',record['id'])
            view.require(checkpoint.get('executionOutcome','completed')=='completed',
                         'JOB_COMPLETION_EVIDENCE_INVALID',record['id'])
    return {'inputSnapshots':RecordAdapter(snapshot_dependencies,validate_snapshot),
            'jobs':RecordAdapter(job_dependencies,validate_job,validate_update=validate_update)}
