"""Exactly scoped, ledger-backed tools over public queries and commands.

The caller owns async scheduling. This synchronous boundary holds no ledger
transaction across a public query, file read, or command submission.
"""
from copy import deepcopy
from contextlib import nullcontext
from uuid import UUID, uuid5

from opendirector_contracts import ContractError
from opendirector_backend.kernel.commands import request_fingerprint
from .placement import position
from .rules import encoded, fingerprint, require
from .tool_reads import ToolReads, node_view
from .tools import ToolRegistry, TOOLS
from .job_tools import TaskReads
from .job_wait import JobWaitCoordinator
from .job_controls import TaskControls
from .media_tools import MediaTools
from .timeline_tools import TimelineTools, READS as TIMELINE_READS, WRITES as TIMELINE_WRITES
from .network_tools import NetworkTools
from .web_tools import WebTools, READS as WEB_READS
from .generation_tools import GenerationTools, READS as GENERATION_READS, WRITES as GENERATION_WRITES
from .motion_tools import MotionTools, READS as MOTION_READS, WRITES as MOTION_WRITES
from .motion_library_tools import MotionLibraryTools, READS as LIBRARY_READS, MANAGEMENT as LIBRARY_MANAGEMENT


class ToolBridge:
    def __init__(self, ledger, queries, commands, assets, nodes,*,web=None,downloads=None,registry=None,library=None):
        self.ledger,self.commands,self.nodes = ledger,commands,nodes
        self.registry=registry if registry is not None else ToolRegistry(nodes.catalog)
        self.reads=ToolReads(queries,assets)
        self.library=library
        self.library_tools=MotionLibraryTools(self,library) if library is not None else None
        names=set(self.registry.definitions)
        self.tasks=TaskReads(self) if names & {'job_list','job_get'} else None
        self.waiter=JobWaitCoordinator(self) if 'await_jobs' in names else None
        self.task_controls=TaskControls(self) if names & {'job_cancel','job_reconcile','job_resume'} else None
        self.generation=GenerationTools(self) if names & (GENERATION_READS | GENERATION_WRITES.keys()) else None
        self.motion=MotionTools(self) if names & (MOTION_READS | MOTION_WRITES.keys()) else None
        self.media=MediaTools(self) if names & {'media_edit_context','media_edit'} else None
        self.timeline=TimelineTools(self) if names & (TIMELINE_READS | TIMELINE_WRITES.keys()) else None
        self.web=WebTools(self,web) if names & WEB_READS else None
        self.network=NetworkTools(self,downloads) if 'asset_import_url' in names else None

    def _state(self, project_id, run_id, call_id):
        with self.ledger.store.transaction() as db:
            run=self.ledger.store.run(db,project_id,run_id)
            call=self.ledger.store.record(db,run_id,call_id,'tool_call')
        return run,call

    @staticmethod
    def _result(name, status='succeeded', *, data=None, code=None, message='', basis=None, operation=None, location=None):
        return dict(tool=name,status=status,data=data,error=dict(code=code,message=message[:2048]) if code else None,
                    basisRef=basis,operationId=operation,location=location)

    def _checked_result(self, run, result):
        self.registry.catalog.validate(TOOLS+'Result',result)
        require(len(encoded(result).encode('utf-8'))<=run['budget']['toolResultBytes'],
                'AGENT_RECORD_TOO_LARGE','工具结果超过预算，请缩小读取范围。')
        return result

    def _settle(self, project_id, run_id, call_id, run, result, *, recovered=False):
        if result['error'] is not None:
            # Keep failures recordable even with a small configured result
            # budget. Full formal business errors remain in OperationLink.
            while len(encoded(result).encode('utf-8'))>run['budget']['toolResultBytes'] and result['error']['message']:
                result['error']['message']=result['error']['message'][:len(result['error']['message'])//2]
        self._checked_result(run,result)
        self.ledger.settle_tool(project_id,run_id,call_id,status=result['status'],result=result,recovered=recovered)
        return result

    def execute(self, project_id, run_id, call_id):
        with self.ledger.execution_guard(run_id, blocking=False) as acquired:
            if not acquired:
                run, call = self._state(project_id, run_id, call_id)
                if call['status'] in {'succeeded','rejected','failed','not_executed'}:
                    return deepcopy(call['result'])
                raise ContractError('AGENT_CALL_IN_PROGRESS', '原调用正在结算，不重复派发。')
            with self.library.accepted(self.library_tools.accepted_items(run_id)) if self.library_tools else nullcontext():
                return self._execute_owned(project_id, run_id, call_id)

    def _execute_owned(self, project_id, run_id, call_id):
        run,call=self._state(project_id,run_id,call_id)
        if call['status'] in {'succeeded','rejected','failed','not_executed'}:
            return deepcopy(call['result'])
        if call['status']=='unknown':
            if call['result'] is not None:return deepcopy(call['result'])
            raise ContractError('AGENT_RECONCILIATION_REQUIRED','原调用仍需核对，本次不重新执行。')
        require(call['status']=='pending','AGENT_CALL_IN_PROGRESS','原调用正在执行或等待结算，本次不重复派发。')
        name=call['intent']['name']
        try:
            # Stop takes precedence over argument processing and tool selection.
            self.ledger._dispatchable(run)
            args=self.registry.arguments(name,call['intent']['arguments'])
            self.registry.authorize(run,name)
            require(set(call['intent']['basisRefs'])==set(self.registry.basis_refs(args)),
                    'AGENT_RECORD_MISMATCH','调用记录中的读取依据与工具参数不符。')
            with self.ledger.store.transaction() as db:
                for reference in call['intent']['basisRefs']:
                    self.ledger.store.record(db,run_id,reference,'read_basis')
        except ContractError as error:
            status='not_executed' if error.code in {'AGENT_NOT_DISPATCHABLE','AGENT_BUDGET_EXHAUSTED'} else 'rejected'
            return self._settle(project_id,run_id,call_id,run,self._result(name,status,code=error.code,message=error.message))
        # Atomic ownership claim: a competing invocation must not settle or
        # submit work belonging to the winner.
        try:self.ledger.dispatch_tool(project_id,run_id,call_id)
        except ContractError as error:
            # A stop can arrive after argument validation but before ownership.
            # Only settle if no competing worker has claimed the call.
            _latest,current=self._state(project_id,run_id,call_id)
            if current['status'] in {'succeeded','rejected','failed','not_executed'}:
                return deepcopy(current['result'])
            if current['status']=='pending' and error.code in {'AGENT_NOT_DISPATCHABLE','AGENT_BUDGET_EXHAUSTED'}:
                return self._settle(project_id,run_id,call_id,run,
                    self._result(name,'not_executed',code=error.code,message=error.message))
            raise
        try:
            if name in LIBRARY_READS:
                result=self.library_tools.read(project_id,run_id,run,name,args)
            elif name in LIBRARY_MANAGEMENT:
                result=self.library_tools.manage(project_id,run_id,call_id,run,name,args)
            elif name=='asset_import_url':
                result=self.network.write(project_id,run_id,call_id,run,args)
                result=self.network.wait_after_submit(project_id,run_id,call_id,run,result)
            elif name in WEB_READS:
                result=self.web.read(project_id,run_id,call_id,run,name,args)
            elif name in TIMELINE_READS:
                result=self.timeline.read(project_id,run_id,run,name,args)
            elif name in TIMELINE_WRITES:
                result=self.timeline.write(project_id,run_id,call_id,run,name,args)
                if name=='timeline_render':result=self.timeline.wait_after_submit(project_id,run_id,call_id,run,result)
            elif name=='media_edit_context':
                result=self.media.read(project_id,run_id,run,args)
            elif name=='media_edit':
                result=self.media.write(project_id,run_id,call_id,run,args)
                result=self.media.wait_after_submit(project_id,run_id,call_id,run,result)
            elif name in MOTION_WRITES:
                result=self.motion.write(project_id,run_id,call_id,run,name,args)
                if name in {'motion_render','motion_extract_frame','motion_repair','motion_inspect'}:result=self.motion.wait_after_submit(project_id,run_id,call_id,run,result)
            elif name in MOTION_READS:
                result=self.motion.read(project_id,run_id,run,name,args)
            elif name in GENERATION_READS:
                result=self.generation.read(project_id,run_id,call_id,run,name,args)
            elif name in GENERATION_WRITES:
                result=self.generation.write(project_id,run_id,call_id,run,name,args)
                if name=='creation_submit':result=self.generation.wait_after_submit(project_id,run_id,call_id,run,result)
            elif name=='await_jobs':
                result=self.waiter.execute(project_id,run_id,call_id,run,args)
            elif name in {'job_list','job_get'}:
                result=self.tasks.read(project_id,run_id,call_id,run,name,args)
            elif name in {'job_cancel','job_reconcile','job_resume'}:
                result=self.task_controls.write(project_id,run_id,call_id,run,name,args)
            elif self.registry.definitions[name]['mode']=='write':
                result=self._write(project_id,run_id,call_id,run,name,args)
            else:
                result=self._read(project_id,run_id,run,name,args)
        except ContractError as error:
            if error.code in {'AGENT_WAIT_SUSPENDED','AGENT_EXECUTION_STALE'}:raise
            status='not_executed' if error.code in {'AGENT_NOT_DISPATCHABLE','AGENT_BUDGET_EXHAUSTED'} else 'failed'
            result=self._result(name,status,code=error.code,message=error.message)
        except Exception:
            result=self._result(name,'failed',code='AGENT_TOOL_FAILED',message='工具读取或参数转换失败。')
        return self._settle(project_id,run_id,call_id,run,result)

    def _save_basis(self, project_id, run_id, snapshot, versions, selections):
        if snapshot is None:return None
        try:
            return self.ledger.save_basis(project_id,run_id,object_versions=versions,selections=selections,snapshot=snapshot)['id']
        except ContractError as error:
            if error.code in {'AGENT_NOT_DISPATCHABLE','AGENT_BUDGET_EXHAUSTED'}:return None
            raise

    def _read(self, project_id, run_id, run, name, args):
        handlers={'project_overview':self.reads.overview,'node_read':self.reads.read_node,
                  'node_history':self.reads.history,'asset_read':self.reads.read_asset}
        limit=args.get('limit',2048 if name in {'node_read','asset_read'} or name=='node_history' and args['mode']=='detail' else 10)
        while True:
            if name in {'node_search','asset_search'}:
                data,snapshot,versions,selections=self.reads.search(project_id,args,limit,assets=name=='asset_search')
            else:data,snapshot,versions,selections=handlers[name](project_id,args,limit)
            # Reserve the bytes needed for an eventual basis UUID before
            # committing evidence. Requery smaller pages rather than drop rows.
            result=self._result(name,data=data,basis='00000000-0000-4000-8000-000000000000' if snapshot else None)
            try:self._checked_result(run,result)
            except ContractError as error:
                if error.code!='AGENT_RECORD_TOO_LARGE' or limit<=1:raise
                limit=max(1,limit//2)
                continue
            result['basisRef']=self._save_basis(project_id,run_id,snapshot,versions,selections)
            return result

    def _node_basis(self, project_id, run_id, reference, node_id):
        with self.ledger.store.transaction() as db:
            value=self.ledger.store.record(db,run_id,reference,'read_basis')
        require(value['fingerprint']==fingerprint({key:value[key] for key in ['objectVersions','selections','snapshot']}),
                'AGENT_BASIS_INVALID','读取依据指纹不符，不能用于修改节点。')
        try:self.registry.catalog.validate(TOOLS+'NodeBasisSnapshot',value['snapshot'])
        except ContractError:
            raise ContractError('AGENT_BASIS_INVALID','请通过 node_read 获取当前节点的编辑依据。') from None
        node=value['snapshot']['node']
        require(value['projectId']==project_id and node['projectId']==project_id and node['id']==node_id,
                'AGENT_BASIS_INVALID','读取依据不属于当前工程或目标节点。')
        version=dict(objectType='node',id=node_id,revision=node['revision'])
        selection=dict(nodeId=node_id,resultVersionId=node['currentResultVersionId'],selectionRevision=node['selectionRevision'])
        require(version in value['objectVersions'] and selection in value['selections'],
                'AGENT_BASIS_INVALID','节点版本或内容选择依据不完整。')
        return value

    def _envelope(self, project_id, run_id, call_id, name, args):
        command=dict(contractVersion=1,projectId=project_id,operationId=str(uuid5(UUID(call_id),'public-operation/0')),
                     command='node.create' if name=='node_create' else 'node.save_text',expectedVersions=[],payload={})
        if name=='node_create':
            state=self.reads.snapshot(project_id)
            anchor=args.get('anchor')
            if anchor:
                basis=self._node_basis(project_id,run_id,anchor['basisRef'],anchor['nodeId'])
                node=basis['snapshot']['node']
                command['expectedVersions']=[dict(objectType='node',id=node['id'],revision=node['revision']),
                    *basis['snapshot']['groupVersions']]
            command['payload']=dict(kind=args['kind'],position=position(state,self.nodes.get(args['kind']),anchor['nodeId'] if anchor else None))
            if 'title' in args:command['payload']['title']=args['title']
        else:
            basis=self._node_basis(project_id,run_id,args['basisRef'],args['nodeId'])
            node=basis['snapshot']['node']
            require(node['kind']=='text','ASSET_KIND_MISMATCH','该节点不是文本节点。')
            asset=basis['snapshot']['asset']
            command['expectedVersions']=[dict(objectType='node',id=node['id'],revision=node['revision'])]
            command['payload']=dict(nodeId=node['id'],text=args['text'],format=args.get('format',asset['metadata'].get('format','plain') if asset else 'plain'),
                baseResultVersionId=node['currentResultVersionId'],baseSelectionRevision=node['selectionRevision'],importToken=None)
        self.commands.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Command',command)
        return command

    def _write(self, project_id, run_id, call_id, run, name, args):
        with self.ledger.store.transaction() as db:
            links=[v for v in self.ledger._records(db,run_id,'operation_link') if v['callId']==call_id]
        # Recovery retains the original position, versions and operation ID.
        # Recomputing an envelope here would either drift or defeat replay.
        command=deepcopy(links[0]['envelope']) if links else (self.library_tools.envelope(project_id,run_id,call_id,args) if name=='motion_library_add' else self._envelope(project_id,run_id,call_id,name,args))
        if links:
            require(len(links)==1 and command['operationId']==str(uuid5(UUID(call_id),'public-operation/0'))
                and command['projectId']==project_id
                and command['command']==('motion.library_add' if name=='motion_library_add' else 'node.create' if name=='node_create' else 'node.save_text'),
                'AGENT_RECORD_MISMATCH','原操作信封与工具调用不符。')
            payload=command['payload']
            require(not links[0].get('recoveryEvidence') or links[0]['recoveryEvidence']['requestFingerprint']==request_fingerprint(command),
                    'AGENT_RECORD_MISMATCH','原操作信封与已核对依据不符。')
            require((name=='node_create' and payload['kind']==args['kind'] and payload.get('title')==args.get('title'))
                or (name=='motion_library_add' and all(payload[k]==args[k] for k in ('libraryId','version')))
                or (name=='text_save' and payload['nodeId']==args['nodeId'] and payload['text']==args['text']
                    and ('format' not in args or payload['format']==args['format'])),
                'AGENT_RECORD_MISMATCH','原操作正文或目标与工具调用不符。')
            if name=='text_save':
                basis=self._node_basis(project_id,run_id,args['basisRef'],args['nodeId'])
                node=basis['snapshot']['node']
                require(command['expectedVersions']==[dict(objectType='node',id=node['id'],revision=node['revision'])]
                    and payload['baseResultVersionId']==node['currentResultVersionId']
                    and payload['baseSelectionRevision']==node['selectionRevision'],
                    'AGENT_RECORD_MISMATCH','原写入版本条件与冻结读取依据不符。')
        link=self.ledger.prepare_operation(project_id,run_id,call_id,sub_index=0,envelope=command)
        if link['status']=='settled':
            return self.receipt_result(project_id,run_id,run,name,command,link,link['receipt'])
        try:self.ledger.dispatch_operation(project_id,run_id,link['id'])
        except ContractError as error:
            if error.code in {'AGENT_NOT_DISPATCHABLE','AGENT_BUDGET_EXHAUSTED'}:
                return self._result(name,'not_executed',code=error.code,message=error.message,operation=command['operationId'])
            raise
        try:
            receipt=self.commands.submit(command,origin='agent')
            self.ledger.settle_operation(project_id,run_id,link['id'],receipt)
        except Exception:
            # Even a transport-looking error can follow a successful commit.
            # Persist uncertainty; never retry or synthesize a rejection receipt.
            self.ledger.mark_operation_unknown(project_id,run_id,link['id'])
            return self._result(name,'unknown',code='AGENT_RECONCILIATION_REQUIRED',
                message='原操作已派发，结果仍需核对；本次不会重复提交。',operation=command['operationId'])
        return self.receipt_result(project_id,run_id,run,name,command,link,receipt)

    def receipt_result(self, project_id, run_id, run, name, command, link, receipt):
        """Project a known original receipt, without re-executing the command."""
        if name=='asset_import_url':return self.network.receipt_result(project_id,run_id,run,name,command,link,receipt)
        if name in TIMELINE_WRITES:return self.timeline.receipt_result(project_id,run_id,run,name,command,link,receipt)
        if name=='media_edit':return self.media.receipt_result(project_id,run_id,run,name,command,link,receipt)
        if name in MOTION_WRITES:return self.motion.receipt_result(project_id,run_id,run,name,command,link,receipt)
        if name in GENERATION_WRITES:
            return self.generation.receipt_result(project_id,run_id,run,name,command,link,receipt)
        if name in {'job_cancel','job_reconcile','job_resume'}:
            return self.task_controls.receipt_result(project_id,run_id,run,name,command,link,receipt)
        if receipt['outcome']=='rejected':
            return self._result(name,'rejected',code=receipt['error']['code'],message=receipt['error']['message'],operation=command['operationId'])
        require(receipt['outcome']=='applied','AGENT_RECORD_MISMATCH','本步骤工具不应返回生成任务。')
        location=dict(nodeId=receipt['location']['nodeId'],resultVersionId=receipt['location']['resultVersionId'],assetId=None)
        basis_ref=None;current=None
        try:
            state,node,_result,asset=self.reads.node_context(project_id,location['nodeId'])
            expected=next((c['revision'] for c in receipt['changes'] if c['objectType']=='node' and c['id']==node['id']),
                          command['expectedVersions'][0]['revision'] if name=='text_save' else 1)
            if node['revision']==expected and node['currentResultVersionId']==location['resultVersionId']:
                snap=self.reads.node_basis(state,node,asset)
                basis_ref=self._save_basis(project_id,run_id,snap,[dict(objectType='node',id=node['id'],revision=node['revision'])],
                    [dict(nodeId=node['id'],resultVersionId=node['currentResultVersionId'],selectionRevision=node['selectionRevision'])])
                current=node
        except Exception:
            # The authoritative operation succeeded. A later read/conflict must
            # not turn it into a failed write or mint a newer implicit baseline.
            pass
        if name in {'node_create','motion_library_add'} and current is not None:
            data=dict(node=node_view(current),basisUnavailable=basis_ref is None)
        elif name=='text_save':
            data=dict(nodeId=location['nodeId'],resultVersionId=location['resultVersionId'],
                noChange=not receipt['changes'],basisUnavailable=basis_ref is None)
        else:data=dict(detailRef=link['id'])
        result=self._result(name,data=data,basis=basis_ref,operation=command['operationId'],location=location)
        try:return self._checked_result(run,result)
        except ContractError as error:
            if error.code!='AGENT_RECORD_TOO_LARGE':raise
            result['data']=dict(detailRef=link['id'])
            return self._checked_result(run,result)
