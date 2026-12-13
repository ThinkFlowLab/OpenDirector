"""Durable working edits and explicit publication through the shared result transaction."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

import rfc8785
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads

from ...kernel.commands import CommandDefinition, CommandResult, Rejection
from ..canvas.commands import location, update
from ..canvas.naming import NodeNames
from ..canvas.sizing import initial_size
from ..assets.lifecycle import require_available
from ..projects.service import utc_now
from .program import SCHEMA, inspect_bytes, compile_program


def document(state, node):
    return next(d for d in state['editorDocuments'] if d['id'] == node['binding']['documentId'])


def require_result_available(state, result):
    require_available(state, result['asset']['assetId'])
    asset = next(a for a in state['assets'] if a['id'] == result['asset']['assetId'])
    for ref in asset['metadata']['dependencies']:
        require_available(state, ref['assetId'])


def document_adapter(catalog=None):
    from .working import adapter
    return adapter(catalog)


class Motions:
    def __init__(self, projects, publication, types, content):
        self.projects, self.publication, self.types, self.content = projects, publication, types, content

    def create(self, tx, command, *, source_node_id=None, node_id=None):
        p = command['payload']
        now = utc_now()
        nid, sid, did = node_id or str(uuid4()), str(uuid4()), str(uuid4())
        profile = self.types.get('motion')
        title = NodeNames(tx.snapshot()['nodes']).take(profile, p.get('title'))
        spec = {'id': sid, 'projectId': command['projectId'], 'schemaVersion': 1, 'revision': 1,
                'createdAt': now, 'updatedAt': now, 'ownerNodeId': nid, 'kind': 'motion',
                'promptParts': [], 'modelBinding': None, 'parameterSchemaKey': None, 'parameters': {}}
        doc = {'id': did, 'projectId': command['projectId'], 'schemaVersion': 1, 'revision': 1,
               'createdAt': now, 'updatedAt': now, 'ownerNodeId': nid, 'kind': 'motion',
               'data': {'baseResultVersionId': None, 'baseSelectionRevision': 0, 'bundle': None, 'loaded': True, 'undoStack': [], 'redoStack': []}}
        node = {'id': nid, 'projectId': command['projectId'], 'schemaVersion': 2, 'revision': 1,
                'createdAt': now, 'updatedAt': now, 'kind': 'motion', 'title': title,
                'binding': {'role': 'editor', 'documentId': did, 'generationSpecId': sid},
                'presentation': {**p['position'], **initial_size(profile), 'initialSize': initial_size(profile),
                                 'zIndex': 0, 'groupId': None, 'visible': True},
                'locked': False, 'currentResultVersionId': None, 'selectionRevision': 0, 'runEpoch': 0}
        if profile.get('sizing', {}).get('mode') == 'content_aspect':
            from .parameters import estimate
            size = estimate(); scale = profile['sizing'].get('displayScale', .4)
            node['presentation'].update(width=size['width'] * scale, height=size['height'] * scale)
        tx.insert('nodes', node)
        tx.insert('generationSpecs', spec)
        tx.insert('editorDocuments', doc)
        from .working import version
        version(tx, doc, command['operationId'])
        if source_node_id:
            from ..canvas.references import add_reference
            add_reference(tx, self.types, nid, source_node_id, insertion=p.get('promptInsertion'))
        return location(nid)

    def context(self, state, payload):
        node = self.content.node(state, payload['nodeId'])
        if node['kind'] != 'motion':
            raise Rejection('NODE_KIND_MISMATCH', '该节点不是动效节点。')
        return node, document(state, node)

    def read(self, pid, result):
        content = self.publication.open_content(pid, result['asset']['assetId'])
        try:
            if content.fingerprint != result['asset']['fingerprint']:
                raise ContractError('ASSET_REF_MISMATCH', '动效素材身份与内容指纹不一致。')
            raw = content.handle.read(1024 * 1024 + 1)
            facts = inspect_bytes(raw, self.types.catalog)
            if facts != content.metadata:
                raise ContractError('ASSET_FILE_CORRUPT', '动效分镜与素材元数据不一致。')
            bundle = loads(raw)
            for ref in bundle['resources'].values():
                try:
                    dependency = self.publication.open_content(pid, ref['assetId'])
                except ContractError as error:
                    messages = {'ASSET_DELETED': '动效依赖素材已删除。', 'ASSET_FILE_MISSING': '动效依赖文件已缺失。',
                                'ASSET_FILE_CORRUPT': '动效依赖文件校验失败。', 'ASSET_NOT_FOUND': '动效依赖素材不存在于当前工程。'}
                    if error.code in messages:
                        raise ContractError(error.code, messages[error.code]) from error
                    raise
                try:
                    if dependency.fingerprint != ref['fingerprint']:
                        raise ContractError('ASSET_REF_MISMATCH', '动效依赖内容不一致。')
                finally:
                    dependency.close()
            return bundle
        finally:
            content.close()

    def versions(self, command, tx):
        node, doc = self.context(tx.snapshot(), command['payload'])
        return {('node', node['id']), ('editor_document', doc['id'])}

    def basis(self, state, payload):
        node, doc = self.context(state, payload)
        self.content.writable(node)
        if node['currentResultVersionId'] != payload['baseResultVersionId'] or node['selectionRevision'] != payload['baseSelectionRevision']:
            raise Rejection('VERSION_CONFLICT', '分镜已变化，请保留调整并重新读取编辑依据。')
        return node, doc

    def validate_bundle(self, pid, state, bundle):
        raw = rfc8785.dumps(bundle)
        facts = inspect_bytes(raw, self.types.catalog)
        for ref in facts['dependencies']:
            asset = next((a for a in state['assets'] if a['id'] == ref['assetId']), None)
            if asset is None or ref != {key: asset[key] for key in ('kind', 'fingerprint')} | {'assetId': asset['id']}:
                raise Rejection('ASSET_REF_MISMATCH', '分镜素材引用不属于当前工程或指纹不一致。')
            try:
                self.publication.open_content(pid, asset['id']).close()
            except ContractError as error:
                messages = {'ASSET_DELETED': '动效依赖素材已删除。', 'ASSET_FILE_MISSING': '动效依赖文件已缺失。',
                            'ASSET_FILE_CORRUPT': '动效依赖文件校验失败。', 'ASSET_NOT_FOUND': '动效依赖素材不存在于当前工程。'}
                if error.code in messages:
                    raise ContractError(error.code, messages[error.code]) from error
                raise
        return raw, facts

    def prepare(self, command, digest):
        from .working import dirty, empty, fingerprint
        p = command['payload']; pid = command['projectId']
        state = self.projects.read(pid)
        node, doc = self.basis(state, p)
        data = deepcopy(doc['data']); op = p['operation']; key = op['key']
        if key not in {'rebase', 'discard'} and (data['baseResultVersionId'] != node['currentResultVersionId'] or
                data['baseSelectionRevision'] != node['selectionRevision']):
            raise Rejection('VERSION_CONFLICT', '正式分镜已变化，工作草稿已保留，请明确更新编辑依据。')
        if key in {'rebase', 'discard'}:
            if key == 'discard':
                result = next((r for r in state['resultVersions'] if r['id'] == node['currentResultVersionId']), None)
                data = empty(node, self.read(pid, result) if result else None)
            else:
                if data['bundle'] is not None:
                    self.validate_bundle(pid, state, data['bundle'])
                data.update(baseResultVersionId=node['currentResultVersionId'], baseSelectionRevision=node['selectionRevision'])
            return {'data': data}
        if key in {'undo', 'redo'}:
            stack = data['undoStack' if key == 'undo' else 'redoStack']
            if not stack:
                raise Rejection('MOTION_HISTORY_EMPTY', '没有可撤销或重做的动效编辑。')
            v = next(v for v in state['documentVersions'] if v['id'] == stack[-1])
            bundle = deepcopy(v['data']['bundle'])
            if not v['data']['loaded']:
                prior = next(r for r in state['resultVersions'] if r['id'] == v['data']['baseResultVersionId'])
                bundle = self.read(pid, prior)
        elif key == 'save':
            bundle = deepcopy(op['bundle'])
        else:
            bundle = deepcopy(data['bundle'])
            if not data['loaded']:
                if key == 'publish': return {'noChange': True}
                result = next(r for r in state['resultVersions'] if r['id'] == data['baseResultVersionId'])
                bundle = self.read(pid, result)
            if bundle is None and key != 'publish':
                raise Rejection('INPUT_NOT_READY', '请先准备有效分镜。')
            if key=='patch':
                from .patching import apply_patch
                bundle=apply_patch(bundle,op['patch'],self.types.catalog)
            elif key not in {'publish'}:
                layer = next((v for v in bundle['scene']['layers'] if v['id'] == op['layerId']), None)
                if layer is None:
                    raise Rejection('MOTION_LAYER_ID', '图层不存在。')
                if key == 'transform': layer['pose'] = deepcopy(op['pose'])
                elif key == 'move': layer['start'] = op['start']
                elif key == 'trim': layer.update({k: op[k] for k in ('start', 'sourceIn', 'sourceOut')})
        if bundle is not None:
            raw, facts = self.validate_bundle(pid, state, bundle)
        # Preserve the intent/identity of an interrupted pre-working-document publication.
        # New working edits never create publication manifests.
        legacy_path = self.publication.layout(pid)['publications'] / (command['operationId'] + '.json')
        if key != 'publish' and legacy_path.exists():
            asset = self.publication.prepare(command, digest)
            if asset['fingerprint'] != fingerprint(bundle):
                raise Rejection('INVALID_PUBLICATION', '原发布内容与保留的编辑请求不一致。')
            return {'asset': asset, 'bundle': bundle, 'legacyPublication': True}
        if key != 'publish':
            return {'bundle': bundle, 'noChange': fingerprint(bundle) == fingerprint(data['bundle']) and key not in {'undo', 'redo'}}
        if not dirty(state, data):
            return {'noChange': True}
        if bundle is None:
            return {'empty': True}
        refs = facts['dependencies']
        path = self.publication.layout(command['projectId'])['publications'] / (command['operationId'] + '.json')
        if path.exists():
            return {'asset': self.publication.prepare(command, digest)}
        upload = self.publication.upload(command['projectId'], 'motion', BytesIO(raw))
        now, aid = utc_now(), str(uuid4())
        asset = {'id': aid, 'projectId': command['projectId'], 'schemaVersion': 1, 'revision': 1,
                 'createdAt': now, 'updatedAt': now, 'kind': 'motion', 'name': node['title'] + '.motion.json',
                 'fingerprint': upload['fingerprint'], 'metadata': facts, 'storageKey': 'assets/' + aid,
                 'provenance': {'sourceKind': 'manual', 'originNode': {'nodeId': node['id'], 'kind': 'motion', 'titleAtCreation': node['title']},
                                'operationId': command['operationId'], 'jobId': None, 'inputSnapshotId': None, 'sourceAssets': refs}}
        prepared = self.publication.publish_plan({'schemaVersion': 1, 'request': command, 'requestFingerprint': digest,
                                                  'importToken': upload['importToken'], 'asset': asset})
        return {'asset': prepared}

    def apply(self, tx, command, prepared):
        from .working import write, version, empty
        node, doc = self.basis(tx.snapshot(), command['payload'])
        data = deepcopy(doc['data']); key = command['payload']['operation']['key']
        previous = node['currentResultVersionId']
        if prepared.get('legacyPublication'):
            bookmark = next((v['id'] for v in tx.snapshot()['documentVersions'] if
                            v['documentId'] == doc['id'] and v['documentRevision'] == doc['revision']), None)
            if bookmark is None: bookmark = version(tx, doc, command['operationId'])
            data.update(bundle=prepared['bundle'], loaded=True,
                        undoStack=[*data['undoStack'], bookmark][-100:], redoStack=[])
            key = 'publish'
        if prepared.get('noChange'):
            for ref in (prepared.get('bundle') or doc['data']['bundle'] or {}).get('resources', {}).values():
                require_available(tx.snapshot(), ref['assetId'])
            return CommandResult(location={'nodeId': node['id'], 'resultVersionId': previous, 'jobId': None})
        if 'data' in prepared:
            write(tx, doc, prepared['data'], command['operationId'])
            return location(node['id'])
        if key != 'publish':
            for ref in (prepared['bundle'] or {}).get('resources', {}).values():
                require_available(tx.snapshot(), ref['assetId'])
            bookmark = next((v['id'] for v in tx.snapshot()['documentVersions'] if
                            v['documentId'] == doc['id'] and v['documentRevision'] == doc['revision']), None)
            if bookmark is None: bookmark = version(tx, doc, command['operationId'])
            if key in {'undo', 'redo'}:
                source, target = ('undoStack', 'redoStack') if key == 'undo' else ('redoStack', 'undoStack')
                data[source].pop(); data[target] = [*data[target], bookmark][-100:]
            else:
                data['undoStack'] = [*data['undoStack'], bookmark][-100:]; data['redoStack'] = []
            data['bundle'] = prepared['bundle']; data['loaded'] = True
            write(tx, doc, data, command['operationId'])
            # Working revision protects concurrent edits without invalidating generation configuration drafts.
            return location(node['id'])
        if prepared.get('empty'):
            update(tx, 'nodes', node, {'currentResultVersionId': None, 'selectionRevision': node['selectionRevision'] + 1})
            from ..canvas.sizing import normalize_node
            normalize_node(tx, node['id'])
            tx.insert('adoptionRecords', {'id': str(uuid4()), 'projectId': node['projectId'], 'schemaVersion': 1,
                'createdAt': utc_now(), 'nodeId': node['id'], 'operationId': command['operationId'], 'jobId': None,
                'resultVersionId': None, 'previousResultVersionId': previous, 'mode': 'explicit', 'outcome': 'adopted',
                'selectionRevisionBefore': node['selectionRevision'], 'selectionRevisionAfter': node['selectionRevision'] + 1, 'reasons': []})
            out = location(node['id'])
        else:
            asset = prepared['asset']
            for ref in asset['metadata']['dependencies']: require_available(tx.snapshot(), ref['assetId'])
            out = self.content.register(tx, command, node, asset, 'manual', source_result_id=previous)
        latest = tx.get('nodes', node['id'])
        data.update(baseResultVersionId=latest['currentResultVersionId'], baseSelectionRevision=latest['selectionRevision'])
        write(tx, doc, data, command['operationId'])
        return out

    def asset_query(self, state, payload):
        asset = next((a for a in state['assets'] if a['id'] == payload['assetId']), None)
        if asset is None:
            raise ContractError('ASSET_NOT_FOUND', '动效素材不存在于当前工程。')
        if asset['kind'] != 'motion':
            raise ContractError('ASSET_KIND_MISMATCH', '该素材不是动效分镜。')
        require_available(state, asset['id'])
        ref = {'assetId': asset['id'], 'kind': 'motion', 'fingerprint': asset['fingerprint']}
        bundle = self.read(state['project']['id'], {'asset': ref})
        return {'assetId': asset['id'], 'fingerprint': asset['fingerprint'],
                'program': compile_program(bundle, self.types.catalog)}

    def query(self, state, payload):
        from .working import dirty
        node, doc = self.context(state, payload)
        working = payload.get('scope') == 'working'
        if working and 'resultVersionId' in payload:
            raise Rejection('INVALID_ARGUMENT', '工作草稿与指定正式历史版本不能同时读取。')
        identity = payload.get('resultVersionId', node['currentResultVersionId'])
        result = next((r for r in state['resultVersions'] if r['id'] == identity and r['nodeId'] == node['id']), None)
        if identity and result is None:
            raise Rejection('NOT_FOUND', '该分镜版本不属于此节点。')
        diagnostic = None
        if working:
            bundle = deepcopy(doc['data']['bundle'])
            try:
                if not doc['data']['loaded']:
                    original = next((r for r in state['resultVersions'] if r['id'] == doc['data']['baseResultVersionId']), None)
                    bundle = self.read(node['projectId'], original) if original else None
                if bundle is not None: self.validate_bundle(node['projectId'], state, bundle)
            except ContractError as error:
                diagnostic = {'code': error.code, 'message': error.message}
        else:
            bundle = self.read(node['projectId'], result) if result else None
        data = doc['data']
        value={'nodeId': node['id'], 'resultVersionId': identity,
                'bundle': bundle if payload.get('includeBundle', True) else None,
                'program': compile_program(bundle, self.types.catalog) if bundle and payload.get('includeProgram') and not diagnostic else None,
                'diagnostic': diagnostic,
                'working': {'baseResultVersionId': data['baseResultVersionId'], 'baseSelectionRevision': data['baseSelectionRevision'],
                    'revision': doc['revision'], 'dirty': dirty(state, data),
                    'conflict': data['baseResultVersionId'] != node['currentResultVersionId'] or data['baseSelectionRevision'] != node['selectionRevision'],
                    'undoCount': len(data['undoStack']), 'redoCount': len(data['redoStack'])} if working else None,
                'tools': [{'key': key, 'available': False, 'reason': 'MOTION_RENDERER_UNAVAILABLE'}
                          for key in ('extractFrame', 'exportVideo', 'download')],
                'expectedVersions': [{'objectType': 'node', 'id': node['id'], 'revision': node['revision']},
                                     {'objectType': 'editor_document', 'id': doc['id'], 'revision': doc['revision']}],
                'operations': [{'key': 'motion.edit', 'available': not node['locked'], 'reason': 'node_locked' if node['locked'] else None}],
                'canRender': False, 'reason': 'MOTION_RENDERER_UNAVAILABLE'}
        if payload.get('includeContent') and bundle and not diagnostic:
            from .content import content_projection
            value['content']=content_projection(bundle)
        return value

    def review(self,state,payload):
        from .review import review_program
        value=self.query(state,{**payload,'includeProgram':True,'includeBundle':False})
        if value['diagnostic']:raise ContractError(value['diagnostic']['code'],value['diagnostic']['message'])
        report=review_program(value['program']) if value['program'] else None;job_id=None
        if report:
            snapshots={v['id']:v for v in state['inputSnapshots']}
            for job in reversed(state['jobs']):
                evidence=(job.get('checkpoint') or {}).get('motionGeneration',{}).get('evidence') or {}
                if evidence.get('review') and evidence['candidateFingerprint']==report['sourceFingerprint']:
                    snapshot=snapshots.get(job['inputSnapshotId'])
                    if snapshot and snapshot['configuration'].get('motionGeneration') and job['targetNodeId']==value['nodeId']:
                        report=deepcopy(evidence['review']);job_id=job['id'];break
        return dict(nodeId=value['nodeId'],resultVersionId=value['resultVersionId'],review=report,evidenceSourceJobId=job_id)

    def definitions(self):
        return [CommandDefinition('motion.edit', SCHEMA + 'EditCommand', self.apply, self.versions,
                                  self.prepare, self.publication.finalize)]


def generation_adapters(models,generator):
    """Existing text connections use one shared checked motion harness."""
    from dataclasses import replace
    from ..models.text_generation import text_adapters
    from .parameters import KEY, REF, DEFAULTS, rules, describe
    return tuple(replace(adapter, key='motion.' + adapter.key, kind='motion',
                         parameter_schema_key=KEY, parameter_schema_ref=REF, defaults=DEFAULTS,
                         parameter_description=describe,
                         output_sizing=rules,
                         model_kind='text', executor_key='local.motion.generate.'+adapter.provider_id,
                         execute=generator.execute,resume=generator.execute,reconcile=generator.reconcile,cancel=generator.cancel,
                         recover_checkpoint=generator.recover_checkpoint,
                         execution_available=lambda:generator.frames is not None and generator.frames.available(),
                         controls={'cancel':True,'reconcile':True,'resumeModes':['restart_local','continue_motion','register_outputs']})
                 for adapter in text_adapters(models))
