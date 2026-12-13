"""Bounded library reads and recoverable writes over the shared catalog service."""
from copy import deepcopy
from uuid import UUID, uuid5

from opendirector_contracts import ContractError
from .rules import fingerprint, require
from ..motion.generation_inputs import text_projection

READS = {'motion_library_list', 'motion_library_get'}
MANAGEMENT = {'motion_library_save', 'motion_library_delete'}


class MotionLibraryTools:
    def __init__(self, bridge, library):
        self.bridge, self.library, self.ledger = bridge, library, bridge.ledger

    def records(self, rid):
        with self.ledger.store.transaction() as db:
            return self.ledger._records(db, rid, 'read_basis')

    def accepted_items(self, rid):
        items = []
        for basis in self.records(rid):
            if basis['snapshot'].get('scope') not in {'motion_library_input', 'motion_library_read'}:
                continue
            require(basis['fingerprint'] == fingerprint({k: basis[k] for k in ('objectVersions', 'selections', 'snapshot')}),
                    'AGENT_BASIS_INVALID', '动效库固定读取依据指纹不符。')
            items.append(basis['snapshot']['item'])
        return items

    def basis(self, pid, rid, args, reference='basisRef'):
        with self.ledger.store.transaction() as db:
            basis = self.ledger.store.record(db, rid, args[reference], 'read_basis')
        snap = basis['snapshot']
        require(basis['projectId'] == pid and snap.get('scope') == 'motion_library_read' and
                basis['fingerprint'] == fingerprint({k: basis[k] for k in ('objectVersions', 'selections', 'snapshot')}),
                'AGENT_BASIS_INVALID', '请先读取指定的动效库版本。')
        item = snap['item']
        require(item['libraryId'] == args['libraryId'] and item['version'] == args.get('version', args.get('expectedVersion')),
                'AGENT_BASIS_INVALID', '动效库读取依据不属于目标版本。')
        return item

    def read(self, pid, rid, run, name, args):
        basis = None
        if name == 'motion_library_list':
            limit=args.get('limit',20)
            while True:
                data = self.library.listing(dict(contractVersion=1, search=args.get('search', ''), source=args.get('source', 'all'),
                                                 after=args.get('after'), limit=limit))
                try:self.bridge._checked_result(run,self.bridge._result(name,data=data))
                except ContractError as error:
                    if error.code!='AGENT_RECORD_TOO_LARGE' or limit<=1:raise
                    limit=max(1,limit//2);continue
                break
        else:
            value = self.library.project_fixed(dict(libraryId=args['libraryId'], version=args['version']),pid)
            source = None
            if args.get('section') == 'source':
                import rfc8785
                text = text_projection(rfc8785.dumps(value['bundle']), author=True)
                source = self.bridge.reads.text_page(text, 'plain', args.get('offset', 0),
                    min(args.get('limit', 4096), 4096, max(256, run['budget']['toolResultBytes'] // 8)))
            data = dict(item=value['item'], source=source)
            # Budget validation precedes recording a basis for a result the model never received.
            self.bridge._checked_result(run, self.bridge._result(name, data=data))
            basis = self.bridge._save_basis(pid, rid, dict(scope='motion_library_read', item=value['item']), [], [])
        return self.bridge._result(name, data=data, basis=basis)

    def envelope(self, pid, rid, call_id, args):
        self.basis(pid, rid, args)
        return dict(contractVersion=1, projectId=pid, operationId=str(uuid5(UUID(call_id), 'public-operation/0')),
                    command='motion.library_add', expectedVersions=[],
                    payload=dict(libraryId=args['libraryId'], version=args['version'], position=None))

    def request(self, pid, rid, call_id, name, args):
        op = str(uuid5(UUID(call_id), 'motion-library-operation'))
        if name == 'motion_library_delete':
            item = self.basis(pid, rid, args)
            return dict(contractVersion=1, operationId=op, libraryId=item['libraryId'], expectedVersion=item['version'])
        node = self.bridge._node_basis(pid, rid, args['basisRef'], args['nodeId'])['snapshot']['node']
        require(node['kind'] == 'motion' and node['currentResultVersionId'] is not None,
                'MOTION_NOT_READY', '请先读取具有正式内容的动效节点。')
        target = args.get('libraryId')
        if target:
            require('libraryBasisRef' in args, 'AGENT_BASIS_INVALID', '更新我的动效前，请读取并明确目标版本。')
            self.basis(pid, rid, args, 'libraryBasisRef')
        else:
            require(args.get('expectedVersion') is None and 'libraryBasisRef' not in args,
                    'AGENT_BASIS_INVALID', '另存新动效不能携带更新目标依据。')
        return dict(contractVersion=1, operationId=op, projectId=pid, nodeId=node['id'],
                    resultVersionId=node['currentResultVersionId'], selectionRevision=node['selectionRevision'],
                    name=args['name'], description=args.get('description', ''),
                    libraryId=target, expectedVersion=args.get('expectedVersion'))

    def original(self, pid, rid, call_id, name, args):
        request = self.request(pid, rid, call_id, name, args)
        records = [v for v in self.records(rid) if v['snapshot'].get('scope') == 'motion_library_operation' and
                   v['snapshot'].get('callId') == call_id]
        if records:
            require(len(records) == 1 and records[0]['snapshot']['request'] == request and
                    records[0]['snapshot']['name'] == name and records[0]['fingerprint'] == fingerprint(
                        {k: records[0][k] for k in ('objectVersions', 'selections', 'snapshot')}),
                    'AGENT_RECORD_MISMATCH', '动效库原写入请求不符。')
        return request, records

    def management_result(self,run,name,request,receipt,detail_ref):
        result=self.bridge._result(name,data=receipt,operation=request['operationId'])
        try:return self.bridge._checked_result(run,result)
        except ContractError as error:
            if error.code!='AGENT_RECORD_TOO_LARGE':raise
            result['data']=dict(detailRef=detail_ref)
            return self.bridge._checked_result(run,result)

    def manage(self, pid, rid, call_id, run, name, args):
        request, records = self.original(pid, rid, call_id, name, args)
        if not records:
            basis = self.bridge._save_basis(pid, rid, dict(scope='motion_library_operation', callId=call_id,
                                                        name=name, request=deepcopy(request)), [], [])
            require(basis is not None, 'AGENT_NOT_DISPATCHABLE', '未保存原写入请求，尚未执行。')
        else:basis=records[0]['id']
        current,_=self.bridge._state(pid,rid,call_id)
        self.ledger._dispatchable(current)
        try:
            value = (self.library.save if name == 'motion_library_save' else self.library.delete)(request)
        except ContractError:
            raise
        except Exception:
            return self.bridge._result(name, 'unknown', code='AGENT_RECONCILIATION_REQUIRED',
                                       message='动效库原操作结果待核对，原请求已保留。', operation=request['operationId'])
        return self.management_result(run,name,request,value,basis)

    def recover(self, pid, rid, run, call):
        name = call['intent']['name']; args = self.bridge.registry.arguments(name, call['intent']['arguments'])
        request, records = self.original(pid, rid, call['id'], name, args)
        # Read the catalog's original receipt only. Reconciliation never performs a write.
        receipt = self.library.receipt(request) if records else None
        if receipt is None:
            self.ledger.recover_pending_call(pid, rid, call['id'], reason='original_not_submitted')
            return
        result = self.management_result(run,name,request,receipt,records[0]['id'])
        self.bridge._settle(pid, rid, call['id'], run, result, recovered=True)
