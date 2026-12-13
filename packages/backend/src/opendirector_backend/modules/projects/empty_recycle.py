"""Fixed-scope, irreversible recycle cleanup, independent of model jobs."""
from copy import deepcopy
from threading import Event,Lock,Thread
from hashlib import sha256

import rfc8785

from opendirector_contracts import ContractError
from .service import utc_now

RECYCLE='urn:opendirector:contracts:v1:recycle#/$defs/'


def empty_fingerprint(request):return 'sha256:'+sha256(rfc8785.dumps(request)).hexdigest()


class RecycleCleanup:
    def __init__(self,recycle):
        self.recycle=recycle;self.ledger=recycle.ledger
        self.catalog=recycle.catalog
        self._stop=Event();self._worker_lock=Lock();self._worker=None

    def require_available(self,project_id):
        claim=self.ledger.purge_claim(project_id)
        if claim:
            code='PROJECT_PURGED' if claim['status']=='purged' else 'PROJECT_PURGING'
            raise ContractError(code,'工程已永久删除。' if code=='PROJECT_PURGED' else '工程正在永久清理，无法读取、恢复或重新提交旧操作。')

    def batches(self):
        batches=[r['batch'] for r in self.ledger.empty_records()]
        # Keep all unresolved batches visible, together with the latest result.
        latest=max(batches,key=lambda b:b['createdAt'],default=None)
        return sorted([b for b in batches if b is latest or any(i['status'] in {'queued','clearing','failed'} for i in b['items'])],
                      key=lambda b:b['createdAt'],reverse=True)

    def get(self,identity):
        record=self.ledger.empty_record(identity)
        if not record:raise ContractError('RECYCLE_BATCH_NOT_FOUND','未找到该清理请求，可核对或重试原请求。')
        if record['batch']['status']=='running':self.resume()
        return deepcopy(record['batch'])

    def start(self,request):
        self.catalog.validate(RECYCLE+'EmptyRequest',request)
        ids=[i['trashId'] for i in request['items']];projects=[i['projectId'] for i in request['items']]
        if len(ids)!=len(set(ids)) or len(projects)!=len(set(projects)):
            raise ContractError('INVALID_ARGUMENT','清理清单不能重复包含同一工程或回收条目。')
        fingerprint=empty_fingerprint(request)
        r=self.recycle;claims=[];entries=[];now=utc_now()
        with r.mutex,self.ledger.lock(),r.projects._mutex:
            old=self.ledger.empty_record(request['operationId'])
            if old:
                if old['requestFingerprint']!=fingerprint:raise ContractError('OPERATION_ID_REUSED','原清理操作 ID 对应其他请求。')
                batch=old['batch']
            else:
                if any(b['status']=='running' for b in self.batches()):
                    raise ContractError('PROJECT_BUSY','已有回收区清理正在执行，请先核对。')
                items=[];pending={p['request']['projectId'] for p in self.ledger.pending()}
                by_id={e['trashId']:e for e in self.ledger.entries()}
                for target in request['items']:
                    entry=by_id.get(target['trashId'])
                    item={**{k:target[k] for k in ['trashId','projectId']},'name':entry['project']['name'] if entry else '回收工程',
                          'status':'queued','error':None}
                    try:
                        self.require_available(target['projectId'])
                        if (not entry or entry['project']['id']!=target['projectId'] or entry['status']!='trashed'
                                or entry['project']['revision']!=target['revision']):
                            raise ContractError('TRASH_ENTRY_UNAVAILABLE','回收条目已变化，本次未清理。')
                        if target['projectId'] in pending or self.ledger.unconfirmed(target['projectId']):
                            raise ContractError('PROJECT_RECEIPT_PENDING','存在尚未核对的回收或操作回执，本次未清理。')
                        if r.projects.store.directory(target['projectId']).exists():
                            raise ContractError('PROJECT_ALREADY_EXISTS','原工程目录仍存在，本次未清理。')
                        signature=self.ledger.archive_identity(entry)
                        r.projects.close(target['projectId'])
                        claims.append(dict(projectId=target['projectId'],trashId=target['trashId'],operationId=request['operationId'],
                                           status='purging',directoryIdentity=signature))
                        entry['status']='purging';entries.append(entry)
                    except (ContractError,OSError) as error:
                        item.update(status='skipped',error=self.error(error))
                    items.append(item)
                batch=dict(contractVersion=1,operationId=request['operationId'],createdAt=now,updatedAt=now,status='running',items=items)
                record=dict(request=deepcopy(request),requestFingerprint=fingerprint,batch=batch)
                self._state(batch);self.ledger.save_empty(record,claims=claims,entries=entries)
        self.resume()
        return deepcopy(batch)

    def retry(self,request):
        self.catalog.validate(RECYCLE+'EmptyRetryRequest',request)
        with self.recycle.mutex,self.ledger.lock():
            record=self.ledger.empty_record(request['operationId'])
            if not record:raise ContractError('RECYCLE_BATCH_NOT_FOUND','未找到该清理请求。')
            changed=False
            for item in record['batch']['items']:
                if item['status']=='failed':item.update(status='queued',error=None)
                else:continue
                changed=True
            if changed:
                self._state(record['batch']);self.ledger.save_empty(record)
        self.resume();return deepcopy(record['batch'])

    @staticmethod
    def error(error):
        return dict(code=getattr(error,'code','RECYCLE_IO_ERROR'),
                    message=error.message if isinstance(error,ContractError) else '文件清理未完成，请处理存储或文件占用问题后重试。')

    @staticmethod
    def _state(batch):
        states={i['status'] for i in batch['items']}
        batch['status']='running' if states&{'queued','clearing'} else 'partial' if states&{'failed','skipped'} else 'completed'
        batch['updatedAt']=utc_now()

    def resume(self):
        with self._worker_lock:
            if self._stop.is_set() or self._worker and self._worker.is_alive():return
            if not any(b['status']=='running' for b in self.batches()):return
            self._worker=Thread(target=self._run,name='opendirector-recycle-cleanup',daemon=True);self._worker.start()

    def _run(self):
        retry_pending=True
        try:
            # A separate file lock prevents competing runtimes from deleting
            # the same tree, without occupying the lifecycle or project locks.
            with self.ledger.files.lock(self.ledger.directory/'empty-worker.lock'):
                while not self._stop.is_set():
                    records=[r for r in self.ledger.empty_records() if r['batch']['status']=='running']
                    if not records:return
                    for record in records:
                        for index,item in enumerate(record['batch']['items']):
                            if self._stop.is_set():return
                            if item['status'] not in {'queued','clearing'}:continue
                            self._clean(record['batch']['operationId'],index)
        except Exception:
            retry_pending=False
            import logging
            logging.getLogger(__name__).exception('Recycle cleanup remains pending in the workspace journal')
        finally:
            # Coordinate with start/retry: a new request arriving just as this
            # worker exits must not be stranded after seeing is_alive().
            with self._worker_lock:self._worker=None
            if retry_pending and not self._stop.is_set():self.resume()

    def _clean(self,identity,index):
        r=self.recycle
        with r.mutex,self.ledger.lock():
            record=self.ledger.empty_record(identity);item=record['batch']['items'][index]
            if item['status'] not in {'queued','clearing'}:return
            claim=self.ledger.purge_claim(item['projectId'])
            if not claim or (claim['operationId'],claim['trashId'])!=(identity,item['trashId']):
                item.update(status='failed',error=dict(code='RECYCLE_INTEGRITY_FAILED',message='清理条目归属不匹配，已停止删除。'))
                self._state(record['batch']);self.ledger.save_empty(record);return
            item.update(status='clearing',error=None);self._state(record['batch']);self.ledger.save_empty(record)
        error=None
        try:self.ledger.remove_archive(item['trashId'],claim['directoryIdentity'],self._stop)
        except (ContractError,OSError) as problem:error=self.error(problem)
        with r.mutex,self.ledger.lock():
            record=self.ledger.empty_record(identity);item=record['batch']['items'][index]
            if error:
                # Stopping checkpoints remain queued for automatic startup recovery.
                item.update(status='queued' if error['code']=='RECYCLE_CLEANUP_STOPPED' else 'failed',error=error)
                self._state(record['batch']);self.ledger.save_empty(record)
            else:
                item.update(status='deleted',error=None);self._state(record['batch'])
                self.ledger.finish_purge(record,item['projectId'])

    def request_stop(self):self._stop.set()

    def close(self):
        self.request_stop()
        with self._worker_lock:worker=self._worker
        if worker:worker.join()
