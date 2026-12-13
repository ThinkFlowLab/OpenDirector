"""Isolated task records; no executor or product test-task capability."""
from copy import deepcopy
from uuid import uuid4


def task_pair(state, status='queued'):
    snapshot = deepcopy(state['inputSnapshots'][0])
    job = deepcopy(state['jobs'][0])
    snapshot.update(id=str(uuid4()), operationId=str(uuid4()))
    job.update(id=str(uuid4()), operationId=snapshot['operationId'], inputSnapshotId=snapshot['id'],
               revision=1, status=status, phase=status, progress=None, outputs=[],
               startedAt=None if status == 'queued' else job['acceptedAt'], finishedAt=None,
               checkpoint=None, error=None, cancelRequested=False, remoteCancellation='not_requested',
               submission={'state':'not_submitted','remoteTaskId':None})
    return snapshot, job
