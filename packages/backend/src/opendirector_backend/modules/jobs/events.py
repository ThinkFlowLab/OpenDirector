"""Internal job facts share the project's operation ledger and change cursor."""
from uuid import uuid4

from ...kernel.commands import request_fingerprint
from ..projects.service import utc_now


def record_event(tx,before,after,event):
    operation_id=str(uuid4());now=utc_now()
    request={'contractVersion':1,'projectId':after['projectId'],'operationId':operation_id,
             'command':'job.record_event','expectedVersions':[
                 {'objectType':'job','id':before['id'],'revision':before['revision']}],
             'payload':{'jobId':after['id'],'executionId':after.get('executionId'),'event':event}}
    changes=tx.changes();cursor=tx.pending_cursor()
    receipt={'contractVersion':1,'projectId':after['projectId'],'operationId':operation_id,
             'command':'job.record_event','outcome':'applied','changeCursor':cursor,
             'changes':changes,'jobIds':[],
             'location':{'nodeId':after['targetNodeId'],'jobId':after['id'],'resultVersionId':None},'error':None}
    tx.record_operation({'schemaVersion':1,'requestFingerprint':request_fingerprint(request),
        'request':request,'receipt':receipt,'origin':'system','committedAt':now},
        {'contractVersion':1,'projectId':after['projectId'],'cursor':cursor,'operationId':operation_id,
         'committedAt':now,'changes':changes})
