"""Recoverable bundle/resource publication and atomic ordinary-node creation."""
from copy import deepcopy
from uuid import UUID, uuid5

import rfc8785
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ...kernel.commands import CommandDefinition, request_fingerprint
from ..assets.publication import encoded
from ..canvas.commands import update
from ..motion.program import inspect_bytes
from ..motion.working import empty, write
from ..projects.service import utc_now
from .service import SCHEMA, bytes_fingerprint


class MotionLibraryInstances:
    def __init__(self, library, motions, generation):
        self.library, self.motions, self.generation = library, motions, generation
        self.publication, self.projects = motions.publication, motions.projects
        self.files = self.publication.files
        self.publication.pending_hooks.append(self.pending_ids)
        self.publication.recovery_hooks.append(self.recover)

    def root(self, pid):
        root = self.publication.layout(pid)['staging'] / 'motion-library'
        self.files.directory(root)
        return root

    def part(self, root, command, asset):
        return root / (command['operationId'] + '.' + asset['id'] + '.part')

    def load(self, path, pid):
        with self.files.read(path) as handle:
            value = loads(handle.read(2 * 1024 * 1024 + 1))
        self.library.checked('AddManifest', value)
        command = value['request']
        if command['projectId'] != pid or command['operationId'] != path.stem or value['requestFingerprint'] != request_fingerprint(command):
            raise ContractError('INVALID_PUBLICATION', '动效库添加请求身份不符。')
        ids = set()
        for asset in value['assets']:
            if asset['projectId'] != pid or asset['provenance']['operationId'] != command['operationId'] or asset['id'] in ids:
                raise ContractError('INVALID_PUBLICATION', '动效库添加素材身份不符。')
            ids.add(asset['id'])
        main = value['assets'][-1]
        if main['kind'] != 'motion' or bytes_fingerprint(rfc8785.dumps(value['bundle'])) != main['fingerprint']:
            raise ContractError('INVALID_PUBLICATION', '动效库添加分镜依据不符。')
        return value

    def prepare(self, command, digest):
        pid = command['projectId']; root = self.root(pid); path = root / (command['operationId'] + '.json')
        with self.files.lock(root / (command['operationId'] + '.lock')):
            previous = self.projects.store.operation(pid, command['operationId'])
            if previous:
                if previous['requestFingerprint'] != digest:
                    raise ContractError('OPERATION_ID_REUSED', '添加请求内容已变化。')
                return None
            if path.exists():
                plan = self.load(path, pid)
                if plan['requestFingerprint'] != digest:
                    raise ContractError('OPERATION_ID_REUSED', '待恢复的添加请求内容已变化。')
            else:
                value = self.library.project_fixed({k: command['payload'][k] for k in ('libraryId', 'version')},pid)
                bundle = deepcopy(value['bundle']); now = utc_now(); namespace = UUID(command['operationId'])
                nid = str(uuid5(namespace, 'motion-node')); assets = []; contents = {}
                def asset(kind, key, raw, metadata, suffix):
                    aid = str(uuid5(namespace, key))
                    row = dict(id=aid, projectId=pid, schemaVersion=1, revision=1, createdAt=now, updatedAt=now,
                        kind=kind, name=value['item']['name'] + suffix, fingerprint=bytes_fingerprint(raw), metadata=metadata,
                        storageKey='assets/' + aid, provenance=dict(sourceKind='manual',
                            originNode=dict(nodeId=nid, kind='motion', titleAtCreation=value['item']['name']),
                            operationId=command['operationId'], jobId=None, inputSnapshotId=None, sourceAssets=[]))
                    assets.append(row); contents[aid] = raw
                    return dict(assetId=aid, kind=kind, fingerprint=row['fingerprint'])
                mapped = {}
                for identity, resource in value['resources'].items():
                    mapped[identity] = asset('image', 'resource/' + identity, value['blobs'][identity], resource['metadata'], '.image')
                for alias, ref in bundle['resources'].items():
                    bundle['resources'][alias] = mapped[ref['assetId']]
                raw = rfc8785.dumps(bundle)
                asset('motion', 'bundle', raw, inspect_bytes(raw, self.library.catalog), '.motion.json')
                plan = dict(schemaVersion=1, request=deepcopy(command), requestFingerprint=digest,
                            nodeId=nid, item=value['item'], bundle=bundle, assets=assets)
                self.library.checked('AddManifest', plan)
                # Own every byte before making the recoverable plan visible.
                for row in assets:
                    part = self.part(root, command, row)
                    if not part.exists():
                        self.files.write_once(part, contents[row['id']])
                    self.publication._verify(part, row['fingerprint'], row['metadata']['sizeBytes'])[0].close()
                self.files.write_once(path, encoded(plan))
            for row in plan['assets']:
                self.publication.publish_verified_file(pid, self.part(root, command, row), row)
            return plan

    def apply(self, tx, command, prepared):
        node_command = deepcopy(command)
        from ..assistant.placement import position
        point = command['payload']['position'] or position(tx.snapshot(), self.motions.types.get('motion'), metadata=prepared['assets'][-1]['metadata'])
        node_command['payload'] = dict(position=point, title=prepared['item']['name'])
        self.motions.create(tx, node_command, node_id=prepared['nodeId'])
        node = tx.get('nodes', prepared['nodeId'])
        for row in prepared['assets'][:-1]:
            tx.insert('assets', row)
        out = self.motions.content.register(tx, command, node, prepared['assets'][-1], 'manual')
        node = tx.get('nodes', node['id'])
        doc = tx.get('editorDocuments', node['binding']['documentId'])
        write(tx, doc, empty(node, prepared['bundle']), command['operationId'])
        self.initialize_generation(tx, node, prepared['bundle'])
        return out

    def initialize_generation(self, tx, node, bundle):
        from ..motion.parameters import DEFAULTS, RESOLUTIONS, KEY
        catalog = self.generation.catalog_for(tx.snapshot(), node)
        model = next((v for v in catalog['items'] if v['modelConfigId'] == catalog['defaultModelConfigId'] and v['capabilities']), None)
        if not model:
            return
        capability = model['capabilities'][0]; parameters = deepcopy(DEFAULTS); scene = bundle['scene']
        for resolution, ratios in RESOLUTIONS.items():
            for ratio, dimensions in ratios.items():
                if dimensions == (scene['width'], scene['height']):
                    parameters.update(ratio=ratio, resolution=resolution)
        seconds = scene['duration'] / scene['ticksPerSecond']
        if seconds.is_integer() and 5 <= seconds <= 15:
            parameters['duration'] = int(seconds)
        spec = tx.get('generationSpecs', node['binding']['generationSpecId'])
        update(tx, 'generationSpecs', spec, dict(parameterSchemaKey=KEY, parameters=parameters,
            modelBinding=dict(modelConfigId=model['modelConfigId'], modelId=model['modelId'], capabilityKey=capability['key'])))

    def finalize(self, command, receipt):
        root = self.root(command['projectId']); path = root / (command['operationId'] + '.json')
        with self.files.lock(root / (command['operationId'] + '.lock')):
            if not path.exists():
                return
            plan = self.load(path, command['projectId'])
            if plan['requestFingerprint'] != request_fingerprint(command):
                raise ContractError('OPERATION_ID_REUSED', '添加请求内容已变化。')
            state = self.projects.read(command['projectId']); saved = {v['id']: v for v in state['assets']}
            for row in plan['assets']:
                if receipt['outcome'] != 'rejected':
                    if saved.get(row['id']) != row:
                        raise ContractError('INVALID_PUBLICATION', '已登记素材与添加计划不符。')
                    self.publication._verify(self.publication.layout(command['projectId'])['assets'] / row['id'], row['fingerprint'], row['metadata']['sizeBytes'])[0].close()
                elif row['id'] not in saved:
                    self.files.remove(self.publication.layout(command['projectId'])['assets'] / row['id'])
                self.files.remove(self.part(root, command, row))
            self.files.remove(path)

    def pending_ids(self, pid):
        return {a['id'] for path in self.root(pid).glob('*.json') for a in self.load(path, pid)['assets']}

    def recover(self, pid, dispatcher, *, resume=False):
        items = []
        for path in sorted(self.root(pid).glob('*.json')):
            try:
                plan = self.load(path, pid); command = plan['request']; record = self.projects.store.operation(pid, command['operationId'])
                receipt = record['receipt'] if record else dispatcher.submit(command) if resume else None
                if receipt:
                    self.finalize(command, receipt)
                items.append(dict(operationId=command['operationId'], assetId=plan['assets'][-1]['id'],
                    status=('rejected' if receipt['outcome'] == 'rejected' else 'committed' if record else 'resumed') if receipt else 'pending',
                    code=receipt['error']['code'] if receipt and receipt['outcome'] == 'rejected' else ''))
            except (ContractError, OSError) as error:
                items.append(dict(operationId=path.stem, assetId=None, status='issue', code=getattr(error, 'code', 'PUBLICATION_IO_ERROR')))
        return items

    def definitions(self):
        return [CommandDefinition('motion.library_add', SCHEMA + 'AddCommand', self.apply, prepare=self.prepare, after_commit=self.finalize)]
