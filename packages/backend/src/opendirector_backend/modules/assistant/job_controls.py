"""Task control bridge with frozen read bases and original public receipts."""
from copy import deepcopy
from uuid import UUID, uuid5
from opendirector_contracts import ContractError
from opendirector_backend.kernel.commands import request_fingerprint
from .rules import fingerprint, require
from .tools import TOOLS


class TaskControls:
    def __init__(self, bridge):self.bridge=bridge;self.ledger=bridge.ledger

    def envelope(self, pid, rid, call_id, name, args):
        with self.ledger.store.transaction() as db:basis=self.ledger.store.record(db,rid,args['basisRef'],'read_basis')
        require(basis['fingerprint']==fingerprint({k:basis[k] for k in ['objectVersions','selections','snapshot']}),
            'AGENT_BASIS_INVALID','任务读取依据指纹不符。')
        try:self.bridge.registry.catalog.validate(TOOLS+'JobBasisSnapshot',basis['snapshot'])
        except ContractError:raise ContractError('AGENT_BASIS_INVALID','请先通过 job_get 获取当前任务的控制依据。') from None
        snap=basis['snapshot'];version=dict(objectType='job',id=args['jobId'],revision=snap['revision'])
        require(basis['projectId']==pid and snap['projectId']==pid and snap['jobId']==args['jobId']
            and basis['objectVersions']==[version] and basis['selections']==[],
            'AGENT_BASIS_INVALID','任务读取依据不属于当前工程或任务。')
        command=dict(contractVersion=1,projectId=pid,operationId=str(uuid5(UUID(call_id),'public-operation/0')),
            command='job.'+name.removeprefix('job_'),expectedVersions=[version],payload=dict(jobId=args['jobId']))
        self.bridge.commands.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Command',command)
        return command

    def write(self, pid, rid, call_id, run, name, args):
        with self.ledger.store.transaction() as db:links=[v for v in self.ledger._records(db,rid,'operation_link') if v['callId']==call_id]
        expected=self.envelope(pid,rid,call_id,name,args)
        if links:
            require(len(links)==1 and links[0]['envelope']==expected,'AGENT_RECORD_MISMATCH','原控制信封与冻结任务读取依据不符。')
            evidence=links[0].get('recoveryEvidence')
            require(not evidence or evidence['requestFingerprint']==request_fingerprint(expected),
                'AGENT_RECORD_MISMATCH','原控制核对依据不符。')
        link=self.ledger.prepare_operation(pid,rid,call_id,sub_index=0,envelope=expected)
        if link['status']=='settled':return self.receipt_result(pid,rid,run,name,expected,link,link['receipt'])
        self.ledger.dispatch_operation(pid,rid,link['id'])
        try:
            receipt=self.bridge.commands.submit(expected,origin='agent')
            self.ledger.settle_operation(pid,rid,link['id'],receipt)
        except Exception:
            self.ledger.mark_operation_unknown(pid,rid,link['id'])
            return self.bridge._result(name,'unknown',operation=expected['operationId'],code='AGENT_RECONCILIATION_REQUIRED',
                message='控制已派发，原回执需核对；不会重新提交或创建任务。')
        return self.receipt_result(pid,rid,run,name,expected,link,receipt)

    def receipt_result(self, pid, rid, run, name, command, link, receipt):
        if receipt['outcome']=='rejected':
            return self.bridge._result(name,'rejected',operation=command['operationId'],code=receipt['error']['code'],message=receipt['error']['message'])
        require(receipt['outcome']=='applied' and receipt['location']['jobId']==command['payload']['jobId'],
            'AGENT_RECORD_MISMATCH','控制回执的任务身份不符。')
        task=None
        try:task=self.bridge.tasks.views(pid,[command['payload']['jobId']])[0][0]
        except Exception:pass  # A later read failure never changes an applied control receipt.
        result=self.bridge._result(name,data=dict(task=task,controlAccepted=True,detailRef=link['id']),operation=command['operationId'])
        try:return self.bridge._checked_result(run,result)
        except ContractError as error:
            if error.code!='AGENT_RECORD_TOO_LARGE':raise
            result['data']['task']=None
            return self.bridge._checked_result(run,result)
