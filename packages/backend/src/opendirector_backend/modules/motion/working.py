"""Durable motion working documents. Only an explicit publish creates a result."""
from copy import deepcopy
from hashlib import sha256

import rfc8785

from ...kernel.commands import Rejection
from ..canvas.commands import update
from ..projects.records import Dependency, RecordAdapter, fixed_asset
from ..media.document_history import record_version as version
from .program import inspect_bytes


def fingerprint(bundle):
    return 'sha256:' + sha256(rfc8785.dumps(bundle)).hexdigest() if bundle is not None else None


def empty(node, bundle=None):
    return {'baseResultVersionId': node['currentResultVersionId'],
            'baseSelectionRevision': node['selectionRevision'], 'bundle': deepcopy(bundle),
            'loaded': True, 'undoStack': [], 'redoStack': []}


def dirty(state, data):
    if not data['loaded']:
        return False
    baseline = next((r for r in state['resultVersions'] if r['id'] == data['baseResultVersionId']), None)
    return fingerprint(data['bundle']) != (baseline['asset']['fingerprint'] if baseline else None)


def write(tx, doc, data, operation_id):
    if data == doc['data']:
        return doc
    update(tx, 'editorDocuments', doc, {'data': data})
    saved = tx.get('editorDocuments', doc['id'])
    version(tx, saved, operation_id)
    return saved


def require_clean(state, node):
    doc = next(d for d in state['editorDocuments'] if d['id'] == node['binding']['documentId'])
    if dirty(state, doc['data']):
        raise Rejection('MOTION_DRAFT_PENDING', '动效仍有未发布调整，请先保存正式版本或明确放弃草稿。')


def adapter(catalog):
    def dependencies(record, view):
        data = record['data']
        if data['baseResultVersionId']:
            yield Dependency('resultVersions', data['baseResultVersionId'], 'data.baseResultVersionId', usage='history')
        for key in ('undoStack', 'redoStack'):
            for identity in data[key]:
                yield Dependency('documentVersions', identity, 'data.' + key, usage='history')
        for name, ref in (data['bundle'] or {}).get('resources', {}).items():
            yield fixed_asset(ref, 'data.bundle.resources/' + name)

    def validate(record, view):
        data = record['data']
        if data['baseResultVersionId']:
            result = view.get('resultVersions', data['baseResultVersionId'])
            view.require(result['nodeId'] == record['ownerNodeId'] and result['asset']['kind'] == 'motion',
                         'MOTION_HISTORY_OWNER', record['id'])
        for key in ('undoStack', 'redoStack'):
            for identity in data[key]:
                v = view.get('documentVersions', identity)
                view.require(v['kind'] == 'motion' and v['ownerNodeId'] == record['ownerNodeId'] and
                             v['documentId'] == record.get('documentId', record['id']),
                             'MOTION_HISTORY_OWNER', record['id'])
        if data['bundle'] is not None:
            inspect_bytes(rfc8785.dumps(data['bundle']), catalog)
    return RecordAdapter(dependencies, validate)
