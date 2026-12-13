"""Library sources become owned project input assets without creating canvas nodes."""
from copy import deepcopy
from uuid import UUID, uuid5

import rfc8785
from opendirector_contracts.catalog import loads
from ...kernel.commands import request_fingerprint
from ..assets.lifecycle import require_available
from ..assets.publication import encoded
from ..assistant.rules import require
from ..motion.program import inspect_bytes
from ..projects.service import utc_now
from .instantiation import MotionLibraryInstances
from .service import bytes_fingerprint, MAX_RESOURCE_BYTES


def input_asset_id(pid, selection, key='bundle'):
    return str(uuid5(UUID(pid), f'motion-library:{selection["libraryId"]}:{selection["version"]}:{key}'))


def library_parts(parts):
    seen = set(); result = []
    for part in parts:
        if part['type'] != 'motion_library':
            continue
        identity = (part['libraryId'], part['version'])
        if identity not in seen:
            result.append(dict(libraryId=identity[0], version=identity[1])); seen.add(identity)
    return result


class MotionLibraryBindings(MotionLibraryInstances):
    def asset_id(self,state,selection,key='bundle'):
        project=state['project']
        return input_asset_id(project.get('archiveOrigin',{}).get('referenceNamespace',project['id']),selection,key)

    def root(self, pid):
        root = self.publication.layout(pid)['staging'] / 'motion-library-references'
        self.files.directory(root)
        return root

    def load(self, path, pid):
        with self.files.read(path) as handle:
            value = loads(handle.read(8 * 1024 * 1024 + 1))
        self.library.checked('ReferenceManifest', value)
        command = value['request']
        require(command['projectId'] == pid and path.stem == command['operationId'] and value['requestFingerprint'] == request_fingerprint(command),
                'INVALID_PUBLICATION', '库参考准备请求身份不符。')
        ids = set()
        for row in value['assets']:
            require(row['projectId'] == pid and row['id'] not in ids and row['provenance']['operationId'] == command['operationId'],
                    'INVALID_PUBLICATION', '库参考素材准备身份不符。')
            ids.add(row['id'])
        return value

    def prepare(self, command, digest):
        selections = library_parts(command['payload']['promptParts'])
        if not selections:
            return None
        pid = command['projectId']; state = self.projects.read(pid)
        node = self.motions.content.node(state, command['payload']['nodeId'])
        require(node['kind'] == 'motion', 'MOTION_LIBRARY_REFERENCE_NOT_ALLOWED', '此节点不支持动效库参考。')
        self.motions.content.writable(node)
        root = self.root(pid); path = root / (command['operationId'] + '.json')
        with self.files.lock(root / (command['operationId'] + '.lock')):
            if path.exists():
                plan = self.load(path, pid)
                require(plan['requestFingerprint'] == digest, 'OPERATION_ID_REUSED', '库参考准备请求已变化。')
            else:
                existing = {v['id']: v for v in state['assets']}; assets = {}; contents = {}; now = utc_now()
                resource_bytes = 0
                for selection in selections:
                    value = self.library.project_fixed(selection,pid); bundle = deepcopy(value['bundle'])
                    resource_bytes += sum(v['metadata']['sizeBytes'] for v in value['resources'].values())
                    require(resource_bytes <= MAX_RESOURCE_BYTES, 'MOTION_LIBRARY_TOO_LARGE',
                            '所选动效的依赖合计超过现有绘制器的64 MiB限制，请减少参考。')
                    def asset(kind, key, raw, metadata, suffix):
                        aid = self.asset_id(state, selection, key); fingerprint = bytes_fingerprint(raw)
                        if aid in existing:
                            require_available(state, aid)
                            old = existing[aid]
                            require(old['kind'] == kind and old['fingerprint'] == fingerprint and old['metadata'] == metadata,
                                    'MOTION_LIBRARY_CONTENT_CORRUPT', '工程中的库参考内容依据不符。')
                            self.publication.open_content(pid, aid).close()
                        elif aid not in assets:
                            assets[aid] = dict(id=aid, projectId=pid, schemaVersion=1, revision=1, createdAt=now, updatedAt=now,
                                kind=kind, name=value['item']['name'] + suffix, fingerprint=fingerprint, metadata=metadata, storageKey='assets/' + aid,
                                provenance=dict(sourceKind='manual', originNode=dict(nodeId=node['id'], kind='motion', titleAtCreation=node['title']),
                                    operationId=command['operationId'], jobId=None, inputSnapshotId=None, sourceAssets=[]))
                            contents[aid] = raw
                        return dict(assetId=aid, kind=kind, fingerprint=fingerprint)
                    mapped = {identity: asset('image', 'resource/' + identity, value['blobs'][identity], resource['metadata'], '.image')
                              for identity, resource in value['resources'].items()}
                    for alias, ref in bundle['resources'].items():
                        bundle['resources'][alias] = mapped[ref['assetId']]
                    raw = rfc8785.dumps(bundle)
                    asset('motion', 'bundle', raw, inspect_bytes(raw, self.library.catalog), '.motion.json')
                if not assets:
                    return None
                plan = dict(schemaVersion=1, request=deepcopy(command), requestFingerprint=digest, assets=list(assets.values()))
                self.library.checked('ReferenceManifest', plan)
                for row in plan['assets']:
                    part = self.part(root, command, row)
                    if not part.exists():
                        self.files.write_once(part, contents[row['id']])
                    self.publication._verify(part, row['fingerprint'], row['metadata']['sizeBytes'])[0].close()
                self.files.write_once(path, encoded(plan))
            for row in plan['assets']:
                self.publication.publish_verified_file(pid, self.part(root, command, row), row)
            return plan

    def apply(self, tx, command, prepared):
        if not prepared:
            return
        current = {v['id']: v for v in tx.snapshot()['assets']}
        for row in prepared['assets']:
            old = current.get(row['id'])
            if old:
                require(old['fingerprint'] == row['fingerprint'] and old['metadata'] == row['metadata'] and old['kind'] == row['kind'],
                        'MOTION_LIBRARY_CONTENT_CORRUPT', '并发保存的库参考内容不符。')
            else:
                tx.insert('assets', row)

    def rows(self, state, parts, accepted=()):
        result = []; assets = {v['id']: v for v in state['assets']}; pid = state['project']['id']
        for selection in library_parts(parts):
            evidence=next((row for row in accepted if row['role']=='reference' and
                all(row['sourceTrace'].get('library',{}).get(k)==v for k,v in selection.items())),None)
            if evidence:
                aid=self.asset_id(state,selection);asset=assets.get(aid)
                require(asset is not None and evidence['asset']==dict(assetId=aid,kind=asset['kind'],fingerprint=asset['fingerprint']) and
                        evidence['metadata']==asset['metadata'],'MOTION_LIBRARY_CONTENT_CORRUPT','已接受的库参考依据已变化。')
                result.append(deepcopy(evidence));continue
            value = self.library.project_fixed(selection,pid); item = value['item']; aid = self.asset_id(state, selection)
            require_available(state, aid)
            asset = assets.get(aid)
            require(asset is not None and asset['kind'] == 'motion', 'MOTION_LIBRARY_REFERENCE_UNSAVED', '动效库参考尚未固定到工程，请保存生成配置。')
            bundle=deepcopy(value['bundle'])
            for alias,ref in bundle['resources'].items():
                bundle['resources'][alias]={**ref,'assetId':self.asset_id(state,selection,'resource/'+ref['assetId'])}
            raw=rfc8785.dumps(bundle)
            require(asset['fingerprint']==bytes_fingerprint(raw) and asset['metadata']==inspect_bytes(raw,self.library.catalog),
                    'MOTION_LIBRARY_CONTENT_CORRUPT','工程中的库参考分镜依据不符。')
            result.append(dict(referenceId=None, role='reference', order=len(result), subjectSlot=None,
                asset=dict(assetId=aid, kind='motion', fingerprint=asset['fingerprint']), metadata=deepcopy(asset['metadata']),
                sourceTrace=dict(nodeId=None, kind='motion', title=item['name'], revision=None, resultVersionId=None,
                    library={**selection, 'fingerprint': item['fingerprint']})))
        return result
