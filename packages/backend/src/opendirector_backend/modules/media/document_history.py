"""Immutable working-document bookmarks shared by timeline and motion editors."""
from copy import deepcopy
from uuid import uuid4

from ..projects.service import utc_now


def record_version(tx, document, operation_id):
    identity = str(uuid4())
    tx.insert('documentVersions', {'id': identity, 'projectId': document['projectId'], 'schemaVersion': 1,
        'createdAt': utc_now(), 'documentId': document['id'], 'ownerNodeId': document['ownerNodeId'],
        'kind': document['kind'], 'documentRevision': document['revision'], 'data': deepcopy(document['data']),
        'operationId': operation_id})
    return identity
