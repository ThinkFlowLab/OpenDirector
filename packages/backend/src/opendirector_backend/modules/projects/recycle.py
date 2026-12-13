"""Recoverable whole-project lifecycle, using the public command and receipt protocol."""
from copy import deepcopy
from contextlib import nullcontext
from threading import RLock
from uuid import UUID, uuid5

from opendirector_contracts import ContractError
from ...kernel.commands import COMMANDS, CommandDefinition, CommandResult, ReceiptUnknown, Rejection
from .service import utc_now
from ..jobs.rules import unsettled_remote

NAMESPACE=UUID('f23fce67-8c32-485f-a4bf-b7351487bec1')
RECYCLE='urn:opendirector:contracts:v1:recycle#/$defs/'


class ProjectRecycleService:
    commands={'project.trash','project.restore'}

    def __init__(self,projects,ledger):
        self.projects,self.ledger=projects,ledger
        self.catalog=projects.store.registry.catalog
        self.mutex=RLock()
        self.dispatcher=None
        self.recovery_issues=[]
        self.activity_guards=[]
        from .empty_recycle import RecycleCleanup
        self.emptying=RecycleCleanup(self)
        projects.store.archive_resolver=self.archive_directory
        projects.store.availability_guard=self.require_active
        projects.store.terminal_guard=self.emptying.require_available

    def current_entry(self,project_id):
        return next((e for e in self.ledger.entries() if e['project']['id']==project_id and e['status'] in {'prepared','trashed','purging'}),None)

    def is_trashed(self,project_id):
        return self.ledger.purge_claim(project_id) is not None or self.current_entry(project_id) is not None

    def require_active(self,project_id):
        self.emptying.require_available(project_id)
        if self.is_trashed(project_id):raise ContractError('PROJECT_TRASHED','画布已移入回收区或正在核对回收操作。')

    def archive_directory(self,project_id):
        entry=self.current_entry(project_id)
        return self.ledger.archive_directory(entry['trashId']) if entry else None

    def operation(self,project_id,operation_id):
        self.emptying.require_available(project_id)
        record=self.ledger.operation(project_id,operation_id)
        if record and record['stage']!='done':raise ReceiptUnknown(record['request'])
        return record

    def _reasons(self,state,directory,ignore_operation=None):
        reasons=[]
        for guard in self.activity_guards:reasons.extend(guard(state['project']['id']))
        active=[job for job in state['jobs'] if job['status'] not in {'succeeded','failed','cancelled'}]
        if active:reasons.append({'code':'PROJECT_TASKS_ACTIVE','message':'画布仍有运行中或需要核对的任务，请处理后再删除。'})
        if any(unsettled_remote(job) for job in state['jobs']):
            reasons.append({'code':'PROJECT_RECONCILIATION_REQUIRED','message':'存在结果尚未核对的远端任务。'})
        manifests=directory/'staging'/'publications'
        if manifests.exists() and any(manifests.iterdir()):
            reasons.append({'code':'PROJECT_PUBLICATION_PENDING','message':'存在尚未完成登记的素材，请完成恢复后再删除。'})
        copies=directory/'staging'/'asset-copies'
        if copies.exists() and any(path.suffix!='.lock' for path in copies.iterdir()):
            reasons.append({'code':'PROJECT_PUBLICATION_PENDING','message':'存在尚未完成的素材复制，请完成恢复后再删除。'})
        imports=directory/'staging'/'file-imports'
        if imports.exists() and any(path.suffix!='.lock' for path in imports.iterdir()):
            reasons.append({'code':'PROJECT_PUBLICATION_PENDING','message':'存在尚未完成的文件导入，请完成恢复后再删除。'})
        deletions=directory/'staging'/'asset-deletions'
        if deletions.exists() and any(path.suffix!='.lock' for path in deletions.iterdir()):
            reasons.append({'code':'PROJECT_PUBLICATION_PENDING','message':'存在尚待完成的素材文件清理，请恢复后再删除画布。'})
        pending=[i for i in self.ledger.unconfirmed(state['project']['id']) if i!=ignore_operation]
        if pending:reasons.append({'code':'PROJECT_RECEIPT_PENDING','message':'存在尚未核对的操作回执，请先核对。'})
        return reasons,pending

    def check(self,project_id):
        self.require_active(project_id)
        state=self.projects.read(project_id)
        reasons,pending=self._reasons(state,self.projects.store.directory(project_id))
        return self.catalog.validate(RECYCLE+'DeleteCheck',{'contractVersion':1,'projectId':project_id,
            'project':state['project'],'allowed':not reasons,'reasons':reasons,'pendingOperationIds':pending})

    def list(self):
        items,issues=[],list(self.recovery_issues)
        for entry in self.ledger.entries():
            if entry['status']=='trashed':
                try:
                    path=self.ledger.archive_directory(entry['trashId'])
                    if not path.is_dir():raise ContractError('RECYCLE_SOURCE_MISSING','回收目录缺失，记录已保留。')
                    items.append({k:entry[k] for k in ['trashId','project','deletedAt']})
                except (ContractError,OSError) as error:
                    issues.append({'trashId':entry['trashId'],'code':getattr(error,'code','RECYCLE_IO_ERROR'),
                                   'message':entry['project']['name']+'：'+(error.message if isinstance(error,ContractError) else '回收目录不可用。')})
            elif entry['status']=='prepared':
                issues.append({'trashId':entry['trashId'],'code':'RECYCLE_PENDING','message':entry['project']['name']+'：回收操作尚待核对。'})
        items.sort(key=lambda e:(e['deletedAt'],e['trashId']),reverse=True)
        self.emptying.resume()
        return self.catalog.validate(RECYCLE+'List',{'contractVersion':1,'items':items,'issues':issues,'emptyBatches':self.emptying.batches()})

    def _rejected(self,command,error,cursor=0):
        value={'contractVersion':1,'projectId':command['projectId'],'operationId':command['operationId'],
            'command':command['command'],'outcome':'rejected','changeCursor':cursor,'changes':[],
            'jobIds':[],'location':None,'error':Rejection(error.code,error.message,recovery='explicit_action').payload()}
        return self.catalog.validate(COMMANDS+'Receipt',value)

    def submit(self,command,fingerprint,origin):
        with self.mutex,self.ledger.lock(),self.projects._mutex:
            self.emptying.require_available(command['projectId'])
            old=self.ledger.operation(command['projectId'],command['operationId'])
            if old:
                if old['requestFingerprint']!=fingerprint:raise ContractError('OPERATION_ID_REUSED','原操作 ID 对应其他请求。')
                if old['stage']=='done':return deepcopy(old['receipt'])
                record=old
            else:
                previous=self.projects.store.operation(command['projectId'],command['operationId'])
                if previous and previous['requestFingerprint']!=fingerprint:
                    raise ContractError('OPERATION_ID_REUSED','原操作 ID 对应其他请求。')
                if any(r['request']['projectId']==command['projectId'] for r in self.ledger.pending()):
                    raise ContractError('PROJECT_LIFECYCLE_PENDING','已有回收操作尚未完成，请核对原操作。')
                entry_id=str(uuid5(NAMESPACE,command['projectId']+':'+command['operationId'])) if command['command']=='project.trash' else command['payload']['trashId']
                record={'schemaVersion':1,'request':deepcopy(command),'requestFingerprint':fingerprint,
                    'entryId':entry_id,'origin':origin,'stage':'prepared','receipt':None}
            try:return self._complete(record,new=old is None)
            except (OSError,ContractError) as error:
                if isinstance(error,ContractError) and error.code=='OPERATION_ID_REUSED':raise
                if self.ledger.operation(command['projectId'],command['operationId']) is not None:
                    raise ReceiptUnknown(command) from error
                record.update(stage='done',receipt=self._rejected(command,error))
                self.ledger.save(record)
                return deepcopy(record['receipt'])

    def _complete(self,record,new=False):
        command=record['request']; identity=command['projectId']; restoring=command['command']=='project.restore'
        self.emptying.require_available(identity)
        entry=self.ledger.entry(record['entryId'])
        active=self.projects.store.directory(identity)
        archive=self.ledger.archive_directory(record['entryId'])
        source,destination=(archive,active) if restoring else (active,archive)
        if new:
            if restoring:
                if not entry or entry['project']['id']!=identity or entry['status']!='trashed':
                    raise ContractError('TRASH_ENTRY_UNAVAILABLE','回收记录已变化，请重新读取。')
                if active.exists():raise ContractError('PROJECT_ALREADY_EXISTS','原画布身份已被占用，未覆盖任何文件。')
            else:self.require_active(identity)
        # A directory move may have completed before its durable final receipt was recorded.
        directory=source if source.is_dir() else destination
        if not directory.is_dir():raise ContractError('RECYCLE_SOURCE_MISSING','画布目录缺失，原登记已保留。')
        existing=self.projects._sessions.get(identity)
        mutex=existing.mutex if existing else nullcontext()
        with mutex:
            temporary=existing is None
            session=existing or self.projects.store.open_directory(identity,directory)
            try:
                previous=session.operation(command['operationId'])
                if previous:
                    if previous['requestFingerprint']!=record['requestFingerprint']:raise ContractError('OPERATION_ID_REUSED','原操作 ID 对应其他请求。')
                    receipt=previous['receipt']
                else:
                    state=session.snapshot()
                    if not restoring:
                        reasons,_=self._reasons(state,directory,command['operationId'])
                        if reasons:raise ContractError(reasons[0]['code'],reasons[0]['message'])
                    if new:
                        if not restoring:
                            entry={'trashId':record['entryId'],'project':state['project'],'deletedAt':utc_now(),'status':'prepared'}
                        self.ledger.save(record,entry)
                    def handler(transaction,_command):
                        if restoring:
                            for definition in self.projects.store.registry.definitions():
                                if definition['mutable']:
                                    for value in transaction.snapshot()[definition['collection']]:
                                        before=value['revision'];value['revision']+=1
                                        transaction.update(definition['collection'],value,before)
                        transaction.mark_lifecycle(removed=not restoring)
                        return CommandResult()
                    definition=CommandDefinition(command['command'],COMMANDS+'Command',handler,
                        lambda _cmd,_tx:{('project',identity)})
                    with session.transaction() as transaction:
                        receipt=self.dispatcher.apply_in_transaction(transaction,command,record['requestFingerprint'],record['origin'],definition)
                project=session.snapshot()['project']
            finally:
                if temporary:session.close()
                else:self.projects.close(identity)
        if receipt['outcome']=='rejected':
            record.update(stage='done',receipt=receipt)
            if not restoring:entry['status']='cancelled'
            self.ledger.save(record,entry)
            return deepcopy(receipt)
        if source.is_dir():
            with self.projects.store.files.lock(self.projects.store.root/'.projects.lock'):
                self.ledger.move(source,destination)
        elif not destination.is_dir():raise ContractError('RECYCLE_SOURCE_MISSING','无法核对目录移动结果。')
        entry.update(project=project,status='restored' if restoring else 'trashed')
        record.update(stage='done',receipt=receipt)
        self.ledger.save(record,entry)
        return deepcopy(receipt)

    def recover(self):
        self.recovery_issues=[]
        self.activity_guards=[]
        with self.mutex,self.ledger.lock(),self.projects._mutex:
            for record in self.ledger.pending():
                try:self._complete(record)
                except (ContractError,OSError) as error:
                    self.recovery_issues.append({'trashId':record['entryId'],'code':getattr(error,'code','RECYCLE_IO_ERROR'),
                        'message':'回收或恢复尚未完成，请使用原操作核对或重试。'})
        self.emptying.resume()
