"""One catalog for packaged and user motion; no project or renderer emulation."""
from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import rfc8785
from opendirector_contracts.catalog import loads
from ..assistant.rules import encoded, fingerprint, require
from ..projects.service import utc_now
from ..skills.service import name_key
from ..motion.program import compile_program, inspect_bytes

SCHEMA = 'urn:opendirector:contracts:v1:motion-library#/$defs/'
MAX_RESOURCE_BYTES = 64 * 1024 * 1024  # Same aggregate limit as the shared frame renderer.


def bytes_fingerprint(raw):
    return 'sha256:' + sha256(raw).hexdigest()


class MotionLibrary:
    def __init__(self, store, catalog, *, motions=None, builtins=None):
        self._accepted = ContextVar('accepted_motion_library', default=())
        self.store, self.catalog, self.motions = store, catalog, motions
        self.decorate = lambda value: value
        self.builtins = {}
        directory = Path(__file__).with_name('builtins')
        entries = loads((directory / 'manifest.json').read_bytes()) if builtins is None else builtins
        for entry in entries:
            bundle = loads((directory / entry['file']).read_bytes()) if 'file' in entry else entry['bundle']
            require(not bundle['resources'], 'MOTION_LIBRARY_BUILTIN_INVALID', '内置资源须完整打包。')
            item = self.metadata(entry['libraryId'], 1, 'builtin', entry['name'], entry['description'],
                                 bundle, {}, entry['updatedAt'])
            require(item['libraryId'] not in self.builtins and not any(name_key(v['item']['name']) == name_key(item['name']) for v in self.builtins.values()),
                    'MOTION_LIBRARY_ID_CONFLICT', '内置动效身份或名称重复。')
            self.builtins[item['libraryId']] = dict(item=item, bundle=bundle, resources={})

    def checked(self, name, value):
        return self.catalog.validate(SCHEMA + name, value)

    def metadata(self, identity, version, source, name, description, bundle, resources, updated):
        raw = rfc8785.dumps(bundle)
        facts = inspect_bytes(raw, self.catalog)
        require(name.strip(), 'MOTION_LIBRARY_NAME_INVALID', '动效名称不能为空。')
        require(set(resources) == {v['assetId'] for v in bundle['resources'].values()},
                'MOTION_LIBRARY_RESOURCE_MISSING', '动效依赖不完整。')
        for ref in bundle['resources'].values():
            row = resources[ref['assetId']]
            require(row['fingerprint'] == ref['fingerprint'] and row['kind'] == ref['kind'] == 'image',
                    'MOTION_LIBRARY_RESOURCE_MISMATCH', '动效依赖身份或类型不符。')
            self.catalog.validate('urn:opendirector:contracts:v1:files#/$defs/UploadReceipt/oneOf/1/properties/metadata', row['metadata'])
        require(sum(v['metadata']['sizeBytes'] for v in resources.values()) <= MAX_RESOURCE_BYTES,
                'MOTION_LIBRARY_TOO_LARGE', '动效依赖合计超过现有绘制器的64 MiB限制。')
        scene = bundle['scene']
        return self.checked('Item', dict(libraryId=identity, version=version, source=source, name=name,
            description=description, fingerprint=fingerprint(dict(name=name, description=description, bundle=bundle, resources=resources)),
            bundleFingerprint=bytes_fingerprint(raw), readOnly=source == 'builtin', updatedAt=updated,
            width=scene['width'], height=scene['height'], duration=scene['duration'],
            ticksPerSecond=scene['ticksPerSecond'], resourceCount=len(resources)))

    def _items(self, db):
        items = [deepcopy(v['item']) for v in self.builtins.values()]
        if db:
            items += [loads(r[0]) for r in db.execute('SELECT metadata FROM items WHERE active=1')]
        require(len({v['libraryId'] for v in items}) == len(items), 'MOTION_LIBRARY_ID_CONFLICT', '动效库身份冲突。')
        return items

    def listing(self, request):
        self.checked('ListRequest', request)
        with self.store.transaction() as db:
            items = self._items(db)
        search = request['search'].strip().casefold()
        items = [v for v in items if (request['source'] == 'all' or request['source'] == v['source']) and
                 (not search or search in (v['name'] + '\n' + v['description']).casefold())]
        items.sort(key=lambda v: (v['name'].casefold(), v['libraryId']))
        digest = fingerprint(dict(search=search, source=request['source'], items=items))
        after = request['after']; offset = after['offset'] if after else 0
        require(not after or after['fingerprint'] == digest, 'MOTION_LIBRARY_CURSOR_STALE', '动效目录已变化，请刷新。')
        require(offset <= len(items), 'MOTION_LIBRARY_CURSOR_INVALID', '动效游标超过目录范围。')
        page = items[offset:offset + request['limit']]; end = offset + len(page)
        return self.checked('ListResponse', dict(contractVersion=1, items=page, total=len(items),
            nextCursor=dict(offset=end, fingerprint=digest) if end < len(items) else None))

    def preview_save(self, request):
        self.checked('SavePreviewRequest', request)
        require(request['name'].strip(), 'MOTION_LIBRARY_NAME_INVALID', '动效名称不能为空。')
        with self.store.transaction() as db:
            match = next((v for v in self._items(db) if name_key(v['name']) == name_key(request['name'])), None)
        return self.checked('SavePreviewResponse', dict(contractVersion=1, match=match))

    def _get(self, db, identity, version=None):
        if identity in self.builtins:
            value = deepcopy(self.builtins[identity])
            require(version is None or version == value['item']['version'], 'MOTION_LIBRARY_VERSION_NOT_FOUND', '内置动效版本不可用。')
            return value
        proof = next((item for item in self._accepted.get() if item['libraryId'] == identity and item['version'] == version), None)
        row = db.execute('SELECT version FROM items WHERE id=?' + ('' if proof else ' AND active=1'), (identity,)).fetchone() if db else None
        require(row is not None, 'MOTION_LIBRARY_NOT_FOUND', '动效不存在或已删除。')
        selected = version if version is not None else row['version']
        row = db.execute('SELECT metadata,bundle,resources FROM versions WHERE id=? AND version=?', (identity, selected)).fetchone()
        require(row is not None, 'MOTION_LIBRARY_VERSION_NOT_FOUND', '动效版本不存在。')
        item, bundle, resources = (loads(row[k]) for k in ('metadata', 'bundle', 'resources'))
        require(proof is None or item == proof, 'MOTION_LIBRARY_CONTENT_CORRUPT', '已接受的动效库版本依据不符。')
        require(item == self.metadata(identity, selected, 'user', item['name'], item['description'], bundle, resources, item['updatedAt']),
                'MOTION_LIBRARY_CONTENT_CORRUPT', '动效版本与内容依据不符。')
        return dict(item=item, bundle=bundle, resources=resources)

    @contextmanager
    def accepted(self, items):
        """Private Run scope, populated only from the server's immutable ledger.

        Catalog removal blocks new inputs. Existing Runs can still read their
        accepted immutable versions; no HTTP request accepts this proof.
        """
        for item in items:
            self.checked('Item', item)
        token = self._accepted.set(tuple(deepcopy(items)))
        try:
            yield
        finally:
            self._accepted.reset(token)

    def project_fixed(self, selection, project_id):
        self.checked('Selection',selection)
        resolver=getattr(self,'project_resolver',None)
        value=resolver(project_id,selection) if resolver else None
        return value if value is not None else self.fixed(selection)

    def fixed(self, selection):
        self.checked('Selection', selection)
        with self.store.transaction() as db:
            value = self._get(db, selection['libraryId'], selection['version'])
            blobs = {}
            for identity, resource in value['resources'].items():
                row = db.execute('SELECT content FROM blobs WHERE fingerprint=?', (resource['fingerprint'],)).fetchone() if db else None
                require(row is not None, 'MOTION_LIBRARY_RESOURCE_MISSING', '动效依赖文件缺失。')
                raw = bytes(row[0])
                require(bytes_fingerprint(raw) == resource['fingerprint'] and len(raw) == resource['metadata']['sizeBytes'],
                        'MOTION_LIBRARY_CONTENT_CORRUPT', '动效依赖校验失败。')
                blobs[identity] = raw
        return {**value, 'blobs': blobs}

    def get(self, request):
        self.checked('GetRequest', request)
        if request.get('projectId') and request['version'] is not None:
            value=self.project_fixed(dict(libraryId=request['libraryId'],version=request['version']),request['projectId'])
        else:
            with self.store.transaction() as db:value=self._get(db,request['libraryId'],request['version'])
            self.fixed(dict(libraryId=value['item']['libraryId'],version=value['item']['version']))
        return self.checked('GetResponse',self.decorate(dict(contractVersion=1,item=value['item'],bundle=value['bundle'],program=compile_program(value['bundle'],self.catalog))))

    def receipt(self, request):
        with self.store.transaction() as db:
            return self._receipt(db, request)

    def _receipt(self, db, request):
        row = db.execute('SELECT fingerprint,response FROM operations WHERE id=?', (request['operationId'],)).fetchone() if db else None
        if row:
            require(row['fingerprint'] == fingerprint(request), 'MOTION_LIBRARY_OPERATION_ID_REUSED', '动效库操作身份已用于其他请求。')
            return self.checked('ActionResponse', loads(row['response']))

    def save(self, request):
        self.checked('SaveRequest', request)
        previous = self.receipt(request)
        if previous:
            return previous
        from ..motion.working import require_clean
        require(self.motions is not None, 'MOTION_LIBRARY_UNAVAILABLE', '动效库未接入工程服务。')
        state = self.motions.projects.read(request['projectId'])
        node, _doc = self.motions.context(state, request)
        require_clean(state, node)
        require(node['currentResultVersionId'] == request['resultVersionId'] and node['selectionRevision'] == request['selectionRevision'],
                'VERSION_CONFLICT', '当前动效已变化，请重新读取保存依据。')
        result = next(r for r in state['resultVersions'] if r['id'] == request['resultVersionId'])
        bundle = self.motions.read(request['projectId'], result)
        resources, blobs = {}, {}
        for ref in bundle['resources'].values():
            if ref['assetId'] in resources:
                continue
            content = self.motions.publication.open_content(request['projectId'], ref['assetId'])
            try:
                require(sum(len(v) for v in blobs.values()) + content.size <= MAX_RESOURCE_BYTES,
                        'MOTION_LIBRARY_TOO_LARGE', '动效依赖合计超过现有绘制器的64 MiB限制。')
                raw = content.handle.read(MAX_RESOURCE_BYTES + 1)
                require(bytes_fingerprint(raw) == ref['fingerprint'], 'MOTION_LIBRARY_RESOURCE_MISMATCH', '动效依赖内容已变化。')
                resources[ref['assetId']] = dict(kind='image', fingerprint=ref['fingerprint'], metadata=deepcopy(content.metadata))
                blobs[ref['assetId']] = raw
            finally:
                content.close()
        return self._save(request, bundle, resources, blobs)

    def _save(self, request, bundle, resources, blobs):
        # Private composition seam: public callers save an identified project result.
        self.checked('SaveRequest', request)
        with self.store.transaction(write=True) as db:
            previous = self._receipt(db, request)
            if previous:
                return previous
            identity = request['libraryId']; version = 1
            require(identity not in self.builtins, 'MOTION_LIBRARY_READ_ONLY', '内置动效只读，请使用新名称另存。')
            if identity:
                old = self._get(db, identity)['item']
                require(old['version'] == request['expectedVersion'], 'MOTION_LIBRARY_VERSION_CONFLICT', '动效库项已更新。')
                require(name_key(old['name']) == name_key(request['name']), 'MOTION_LIBRARY_NAME_CHANGED', '不同名称请另存为新动效。')
                version = old['version'] + 1
            else:
                require(request['expectedVersion'] is None, 'MOTION_LIBRARY_VERSION_CONFLICT', '新建动效不能指定旧版本。')
                identity = str(uuid4())
            match = next((v for v in self._items(db) if name_key(v['name']) == name_key(request['name'])), None)
            require(not match or match['source'] != 'builtin', 'MOTION_LIBRARY_BUILTIN_NAME_CONFLICT', '该名称属于内置动效，请使用其他名称。')
            require(not match or match['libraryId'] == identity, 'MOTION_LIBRARY_NAME_CONFLICT', '已存在同名动效，请明确确认更新目标及版本。')
            item = self.metadata(identity, version, 'user', request['name'], request['description'], bundle, resources, utc_now())
            for key, resource in resources.items():
                raw = blobs.get(key)
                require(isinstance(raw, bytes) and bytes_fingerprint(raw) == resource['fingerprint'] and len(raw) == resource['metadata']['sizeBytes'],
                        'MOTION_LIBRARY_RESOURCE_MISMATCH', '动效依赖文件不完整或内容不符。')
                existing = db.execute('SELECT content FROM blobs WHERE fingerprint=?', (resource['fingerprint'],)).fetchone()
                require(existing is None or bytes(existing[0]) == raw, 'MOTION_LIBRARY_CONTENT_CORRUPT', '已有动效依赖校验失败。')
                db.execute('INSERT INTO blobs VALUES(?,?) ON CONFLICT(fingerprint) DO NOTHING', (resource['fingerprint'], raw))
            db.execute('INSERT INTO items VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET version=excluded.version,metadata=excluded.metadata',
                       (identity, version, encoded(item)))
            db.execute('INSERT INTO versions VALUES(?,?,?,?,?)', (identity, version, encoded(item), encoded(bundle), encoded(resources)))
            return self._record(db, request, 'save', item)

    def _record(self, db, request, action, item):
        response = self.checked('ActionResponse', dict(contractVersion=1, operationId=request['operationId'], action=action, item=item))
        db.execute('INSERT INTO operations VALUES(?,?,?)', (request['operationId'], fingerprint(request), encoded(response)))
        return response

    def delete(self, request):
        self.checked('DeleteRequest', request)
        with self.store.transaction(write=True) as db:
            previous = self._receipt(db, request)
            if previous:
                return previous
            require(request['libraryId'] not in self.builtins, 'MOTION_LIBRARY_READ_ONLY', '内置动效不能删除。')
            item = self._get(db, request['libraryId'])['item']
            require(item['version'] == request['expectedVersion'], 'MOTION_LIBRARY_VERSION_CONFLICT', '动效库项已更新。')
            db.execute('UPDATE items SET active=0 WHERE id=?', (item['libraryId'],))
            # Keep immutable bytes for accepted inputs. No eager GC on directory deletion.
            return self._record(db, request, 'delete', item)
