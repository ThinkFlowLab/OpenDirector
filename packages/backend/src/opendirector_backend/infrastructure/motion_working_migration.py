"""Upgrade result-based edit stacks to recoverable document history without republishing."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid5

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads

NAMESPACE = UUID('d026813e-dd09-4e32-8c52-37c8214f5873')


def migrate_motion_working(connection, registry, encode, table, *, reindex=True):
    header, cursor = connection.execute('SELECT payload,change_cursor FROM project_header').fetchone()
    state = registry.empty(loads(header)); state['changeCursor'] = cursor
    for name, in connection.execute('SELECT name FROM collection_manifest'):
        state[name] = [loads(r[0]) for r in connection.execute('SELECT payload FROM ' + table(name))]
    root = Path(connection.execute('PRAGMA database_list').fetchone()[2]).parent
    results = {r['id']: r for r in state['resultVersions']}; assets = {a['id']: a for a in state['assets']}
    nodes = {n['id']: n for n in state['nodes']}; versions = []

    def content(identity):
        if identity is None: return None, True
        result = results.get(identity)
        if not result or result['asset']['kind'] != 'motion':
            raise ContractError('MOTION_HISTORY_OWNER', str(identity))
        asset = assets[result['asset']['assetId']]
        if asset['storageKey'] != 'assets/' + asset['id'] or (root / 'assets').is_symlink():
            raise ContractError('INVALID_ASSET_PATH', asset['id'])
        path = root / asset['storageKey']
        if path.is_symlink(): raise ContractError('INVALID_ASSET_PATH', asset['id'])
        if not path.is_file(): return None, False  # Retain unavailable historical identities.
        with path.open('rb') as handle: raw = handle.read(1048577)
        if 'sha256:' + sha256(raw).hexdigest() != asset['fingerprint']:
            return None, False
        return loads(raw), True

    bookmarks = {}
    def bookmark(doc, identity):
        key = (doc['id'], identity)
        if key in bookmarks: return bookmarks[key]
        uid = str(uuid5(NAMESPACE, doc['id'] + ':' + str(identity)))
        bookmarks[key] = uid
        bundle, loaded = content(identity)
        versions.append({'id': uid, 'projectId': doc['projectId'], 'schemaVersion': 1,
            'createdAt': doc['createdAt'], 'documentId': doc['id'], 'ownerNodeId': doc['ownerNodeId'],
            'kind': 'motion', 'documentRevision': 1 + max([v['documentRevision'] for v in [*state['documentVersions'], *versions] if v['documentId'] == doc['id']], default=0),
            'operationId': str(uuid5(NAMESPACE, 'operation:' + uid)),
            'data': {'baseResultVersionId': identity, 'baseSelectionRevision': 0,
                     'bundle': bundle, 'loaded': loaded, 'undoStack': [], 'redoStack': []}})
        return uid

    def upgrade(doc, owner=None):
        if not doc or doc.get('kind') != 'motion' or 'baseResultVersionId' in doc['data']: return doc
        value = deepcopy(doc); node = owner or nodes.get(doc['ownerNodeId'])
        identity = node['currentResultVersionId'] if node else None
        bundle, loaded = content(identity)
        value['data'] = {'baseResultVersionId': identity, 'baseSelectionRevision': node['selectionRevision'] if node else 0,
            'bundle': bundle, 'loaded': loaded,
            **{k: [bookmark(doc, i) for i in doc['data'][k]] for k in ('undoStack', 'redoStack')}}
        return value

    state['editorDocuments'] = [upgrade(d) for d in state['editorDocuments']]
    state['documentVersions'] = [upgrade(d) for d in state['documentVersions']]
    if connection.execute("SELECT 1 FROM sqlite_master WHERE name='canvas_action_history'").fetchone():
        for seq, raw in connection.execute('SELECT sequence,payload FROM canvas_action_history').fetchall():
            entry = loads(raw)
            owners = {side: {**nodes, **{p['id']: p[side] for p in entry.get('patches', []) if p['collection'] == 'nodes' and p[side]}} for side in ('before', 'after')}
            for patch in entry.get('patches', []):
                if patch['collection'] != 'editorDocuments': continue
                for side in ('before', 'after'):
                    original = patch[side]
                    patch[side] = upgrade(original, owners[side].get(original['ownerNodeId'])) if original else None
                for field in patch['fields']:
                    if field['path'] == ['data']:
                        for side in ('before', 'after'):
                            if patch[side]: field[side] = deepcopy(patch[side]['data'])
            connection.execute('UPDATE canvas_action_history SET payload=? WHERE sequence=?', (encode(entry), seq))
    # Old motion stages did not create documentVersions. Allocate distinct internal revisions.
    for doc in state['editorDocuments']:
        if doc['kind'] != 'motion': continue
        if any(v['documentId'] == doc['id'] for v in versions):
            old = doc['revision']; doc['revision'] = max(old, max(v['documentRevision'] for v in versions if v['documentId'] == doc['id']) + 1)
            connection.execute('UPDATE record_identities SET last_revision=? WHERE id=?', (doc['revision'], doc['id']))
        if not any(v['documentId'] == doc['id'] and v['documentRevision'] == doc['revision'] for v in state['documentVersions']):
            uid = str(uuid5(NAMESPACE, 'current:' + doc['id']))
            versions.append({'id': uid, 'projectId': doc['projectId'], 'schemaVersion': 1, 'createdAt': doc['createdAt'],
                'documentId': doc['id'], 'ownerNodeId': doc['ownerNodeId'], 'kind': 'motion',
                'documentRevision': doc['revision'], 'operationId': str(uuid5(NAMESPACE, 'operation:' + uid)), 'data': deepcopy(doc['data'])})
    state['documentVersions'].extend(versions)
    for name in ('editorDocuments', 'documentVersions'):
        for doc in state[name]:
            if doc['kind'] != 'motion': continue
            if doc in versions:
                connection.execute('INSERT INTO record_identities VALUES(?,?,?,?,?)', (doc['id'], name, None, 0, '{}'))
                connection.execute('INSERT INTO ' + table(name) + ' VALUES(?,?,?)', (doc['id'], None, encode(doc)))
            else:
                connection.execute('UPDATE ' + table(name) + ' SET revision=?,payload=? WHERE id=?', (doc.get('revision'), encode(doc), doc['id']))
    if not reindex:
        # A v7 project still needs its layout/configuration normalization.
        # The following v8→v9 step validates the complete chain and rebuilds usages.
        return
    # Migration changes dependencies without ordinary record transactions.
    # Rebuild the index so cleanup/usage queries also see unpublished work.
    dependencies = registry.validate(state)
    connection.execute('DELETE FROM record_dependencies')
    connection.executemany('INSERT INTO record_dependencies VALUES(?,?,?,?,?,?,?)',
        [(name, identity, d.field, d.target_collection, d.target_id, int(d.required), d.usage)
         for name, identity, d in dependencies])
