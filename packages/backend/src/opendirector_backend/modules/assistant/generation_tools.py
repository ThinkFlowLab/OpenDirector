"""Creation tools over the shared generation catalog, queries and command journal."""
import asyncio
from copy import deepcopy
from uuid import UUID,uuid5
from opendirector_contracts import ContractError
from .submitted_jobs import SubmittedJobs
from .rules import fingerprint,require
from .tools import TOOLS
from .tool_reads import node_view

WRITES={'generation_save':'generation.save','reference_add':'reference.add','reference_remove':'reference.remove',
        'creation_submit':'creation.submit','node_select_result':'node.select_result'}
READS={'generation_catalog','generation_get','audio_voices','creation_preflight'}


class GenerationTools(SubmittedJobs):
    def __init__(self,bridge):
        self.bridge=bridge;self.ledger=bridge.ledger;self.queries=bridge.reads.queries
        self.models=self.queries.generation.models

    def query(self,pid,name,payload):return self.bridge.reads.query(pid,name,payload)

    def request_descriptors(self,pid,rid,descriptors):
        """Narrow the next motion save to its read target and actual parameter types.

        This is a request hint, never new execution authority. Raw arguments still
        pass the registry, read-basis fence and public command validation.
        """
        if not any(v['name']=='generation_save' for v in descriptors):return descriptors,[]
        with self.ledger.store.transaction() as db:
            bases=[v for v in self.ledger._records(db,rid,'read_basis') if v['snapshot'].get('scope')=='generation_current']
        if not bases:return descriptors,[]
        basis=bases[-1];fixed=basis['snapshot'];config=fixed['configuration'];nid=fixed['nodeId']
        if config['node']['kind']!='motion':return descriptors,[]
        self.basis(pid,rid,basis['id'],nid,'generation_current')
        current=self.query(pid,'generation.get',dict(nodeId=nid))
        if current['expectedVersions']!=basis['objectVersions']:return descriptors,[]
        directory=self.catalog(pid,dict(nodeId=nid));spec=current['spec'];binding=spec['modelBinding'] if spec else None
        options=[c for m in directory['items'] for c in m['capabilities'] if c['execution']['available'] and
            (not binding or m['modelConfigId']==binding['modelConfigId'] and c['key']==binding['capabilityKey'])]
        schemas=[c['parameterSchema'] for c in options]
        if not schemas or any(s!=schemas[0] for s in schemas):return descriptors,[]
        result=deepcopy(descriptors);descriptor=next(v for v in result if v['name']=='generation_save')
        parameters=deepcopy(schemas[0]);parameters.pop('required',None)
        descriptor['inputSchema']['properties']['parameters']=parameters
        descriptor['inputSchema']['properties']['nodeId']['enum']=[nid]
        descriptor['description']+=' 当前参数结构对应刚读取的动效节点 '+nid+'；编辑其他节点前先 generation_get。'
        return result,[dict(basisRef=basis['id'],descriptor=deepcopy(descriptor))]

    def catalog(self,pid,args):
        payload={k:deepcopy(args[k]) for k in ['kind','nodeId','parameters'] if k in args}
        value=self.query(pid,'generation.catalog',payload)
        if args.get('modelConfigId'):value['items']=[i for i in value['items'] if i['modelConfigId']==args['modelConfigId']]
        return {k:value[k] for k in ['kind','nodeId','items','defaultModelConfigId','modelSettingsRevision']}

    def fixed_references(self,pid,rid,configuration):
        with self.ledger.store.transaction() as db:
            fixed={b['snapshot']['nodeId']:b['snapshot'] for b in self.ledger._records(db,rid,'read_basis') if b['snapshot'].get('scope')=='input_reference'}
        if not fixed:return
        state=self.bridge.reads.snapshot(pid);nodes={n['id']:n for n in state['nodes']}
        for ref in configuration['references']:
            nid=ref['sourceNodeId']
            if nid in fixed:
                require(nid in nodes and nodes[nid]['currentResultVersionId']==fixed[nid]['resultVersionId'],
                    'AGENT_REFERENCE_CHANGED','本轮明确引用的源内容已变化，未改用新版本；请确认后重新发起。')

    def read(self,pid,rid,call_id,run,name,args):
        snapshot=None;versions=[];selections=[]
        if name=='generation_catalog':data=self.catalog(pid,args)
        elif name=='audio_voices':data=asyncio.run(self.models.action(dict(contractVersion=1,action='voices',id=args['modelConfigId'])))
        elif name=='generation_get':
            value=self.query(pid,'generation.get',dict(nodeId=args['nodeId']))
            require(value['node']['kind'] in {'text','image','video','audio','motion'},'NODE_KIND_MISMATCH','该类型不支持模型生成。')
            data=dict(node=node_view(value['node']),spec=value['spec'],references=value['references'],modelAvailability=value['modelAvailability'],changeCursor=value['changeCursor'])
            snapshot=dict(scope='generation_current',projectId=pid,nodeId=args['nodeId'],configuration=value,modelSettingsRevision=self.models.generation_state()['revision'])
            versions=value['expectedVersions'];n=value['node'];selections=[dict(nodeId=n['id'],resultVersionId=n['currentResultVersionId'],selectionRevision=n['selectionRevision'])]
        else:
            configuration=self.query(pid,'generation.get',dict(nodeId=args['nodeId']));self.fixed_references(pid,rid,configuration)
            data=self.query(pid,'creation.preflight',dict(nodeId=args['nodeId']))
            with self.ledger.store.transaction() as db:
                fixed={b['snapshot']['nodeId']:b['snapshot']['resultVersionId'] for b in self.ledger._records(db,rid,'read_basis') if b['snapshot'].get('scope')=='input_reference'}
            require(all(i['sourceNodeId'] not in fixed or i['resultVersionId']==fixed[i['sourceNodeId']] for i in data['resolvedInputs']),
                'AGENT_REFERENCE_CHANGED','本轮固定参考在预检期间已变化，未采用新内容。')
            if data['executionAvailable'] and data.get('inputBasisFingerprint'):
                snapshot=dict(scope='generation_preflight',projectId=pid,nodeId=args['nodeId'],specId=data['specId'],
                    inputBasisFingerprint=data['inputBasisFingerprint'],expectedVersions=configuration['expectedVersions'])
                versions=configuration['expectedVersions']
        result=self.bridge._result(name,data=data,basis='00000000-0000-4000-8000-000000000000' if snapshot else None)
        self.bridge._checked_result(run,result)
        result['basisRef']=self.bridge._save_basis(pid,rid,snapshot,versions,selections)
        return result

    def basis(self,pid,rid,reference,nid,scope):
        with self.ledger.store.transaction() as db:value=self.ledger.store.record(db,rid,reference,'read_basis')
        require(value['projectId']==pid and value['fingerprint']==fingerprint({k:value[k] for k in ['objectVersions','selections','snapshot']}),
            'AGENT_BASIS_INVALID','生成读取依据指纹或工程不符。')
        try:self.bridge.registry.catalog.validate(TOOLS+('PreflightBasisSnapshot' if scope=='generation_preflight' else 'GenerationBasisSnapshot'),value['snapshot'])
        except ContractError:raise ContractError('AGENT_BASIS_INVALID','请重新读取生成配置或执行预检，不能混用节点、历史或其他任务依据。') from None
        require(value['snapshot']['nodeId']==nid and value['snapshot']['projectId']==pid and value['snapshot']['scope']==scope,
            'AGENT_BASIS_INVALID','生成依据不属于目标节点。')
        return value

    def save_payload(self,pid,rid,args,basis):
        config=basis['snapshot']['configuration'];spec=config['spec'];old=spec['modelBinding'] if spec else None
        directory=self.catalog(pid,dict(nodeId=args['nodeId']))
        require(directory['modelSettingsRevision']==basis['snapshot']['modelSettingsRevision'],'MODEL_CONFIGURATION_CHANGED','生成模型目录已变化，请重新读取配置。')
        chosen=args.get('modelConfigId') or (old['modelConfigId'] if old else directory['defaultModelConfigId'])
        usable=[m for m in directory['items'] if m['hasKey'] and any(c['execution']['available'] for c in m['capabilities'])]
        if chosen is None and len(usable)==1:chosen=usable[0]['modelConfigId']
        require(chosen is not None,'MODEL_NOT_CONFIGURED','请指定模型或配置分类默认模型。')
        item=next((i for i in directory['items'] if i['modelConfigId']==chosen),None)
        require(item is not None,'MODEL_CONFIG_NOT_FOUND','原模型已失效，未静默改用其他模型。')
        key=args.get('capabilityKey') or (old['capabilityKey'] if old and old['modelConfigId']==chosen else None)
        caps=[c for c in item['capabilities'] if c['execution']['available']]
        cap=next((c for c in caps if c['key']==key),None) if key else caps[0] if len(caps)==1 else None
        require(cap is not None,'MODEL_UNAVAILABLE','所选模型没有明确可用的生成能力。')
        same=bool(old and old['modelConfigId']==chosen and old['capabilityKey']==cap['key'])
        same_motion_contract=bool(spec and config['node']['kind']=='motion' and cap['parameterSchemaKey'] is not None
                                  and spec['parameterSchemaKey']==cap['parameterSchemaKey'])
        parameters=deepcopy(spec['parameters'] if same or same_motion_contract else cap['defaults']);parameters.update(deepcopy(args.get('parameters',{})))
        # Re-evaluate dynamic video mode/ratio/duration schemas with references.
        updated=self.catalog(pid,dict(nodeId=args['nodeId'],parameters=parameters,modelConfigId=chosen))
        require(updated['modelSettingsRevision']==directory['modelSettingsRevision'],'MODEL_CONFIGURATION_CHANGED','选择期间模型配置已变化。')
        effective=next(c for c in updated['items'][0]['capabilities'] if c['key']==cap['key'])
        return dict(nodeId=args['nodeId'],specId=spec['id'] if spec else None,
            promptParts=deepcopy(args.get('promptParts',spec['promptParts'] if spec else [])),
            modelBinding=dict(modelConfigId=chosen,modelId=item['modelId'],capabilityKey=cap['key']),
            parameterSchemaKey=effective['parameterSchemaKey'],parameters=parameters)

    def envelope(self,pid,rid,call_id,name,args):
        node_id=args['nodeId']
        if name=='node_select_result':
            basis=self.bridge._node_basis(pid,rid,args['basisRef'],node_id);versions=[dict(objectType='node',id=node_id,revision=basis['snapshot']['node']['revision'])]
            payload=dict(nodeId=node_id,resultVersionId=args['resultVersionId'])
        elif name=='creation_submit':
            basis=self.basis(pid,rid,args['basisRef'],node_id,'generation_preflight');snap=basis['snapshot'];versions=snap['expectedVersions']
            require(versions==basis['objectVersions'],'AGENT_BASIS_INVALID','预检对象版本不符。')
            payload=dict(nodeId=node_id,specId=snap['specId'],source='generation',expectedInputFingerprint=snap['inputBasisFingerprint'])
        else:
            basis=self.basis(pid,rid,args['basisRef'],node_id,'generation_current');config=basis['snapshot']['configuration'];versions=deepcopy(config['expectedVersions'])
            require(versions==basis['objectVersions'],'AGENT_BASIS_INVALID','生成对象版本不符。')
            if name=='generation_save':payload=self.save_payload(pid,rid,args,basis)
            elif name=='reference_add':
                source=self.bridge._node_basis(pid,rid,args['sourceBasisRef'],args['sourceNodeId'])
                versions.extend(v for v in source['objectVersions'] if v not in versions)
                payload=dict(targetNodeId=node_id,sourceNodeId=args['sourceNodeId'],role='reference')
                self.fixed_references(pid,rid,dict(references=[dict(sourceNodeId=args['sourceNodeId'])]))
            else:
                ref=next((r for r in config['references'] if r['id']==args['referenceId']),None)
                require(ref is not None,'AGENT_BASIS_INVALID','该参考不在读取的目标配置中。')
                versions.append(dict(objectType='reference',id=ref['id'],revision=ref['revision']))
                payload=dict(referenceId=ref['id'])
        command=dict(contractVersion=1,projectId=pid,operationId=str(uuid5(UUID(call_id),'public-operation/0')),command=WRITES[name],expectedVersions=versions,payload=payload)
        self.bridge.commands.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Command',command)
        return command

    def write(self,pid,rid,call_id,run,name,args):
        with self.ledger.store.transaction() as db:links=[v for v in self.ledger._records(db,rid,'operation_link') if v['callId']==call_id]
        # Frozen envelopes are replayed only after the original-command fence.
        command=deepcopy(links[0]['envelope']) if links else self.envelope(pid,rid,call_id,name,args)
        if links:
            require(len(links)==1 and command['projectId']==pid and command['command']==WRITES[name]
                and command['operationId']==str(uuid5(UUID(call_id),'public-operation/0')),'AGENT_RECORD_MISMATCH','原生成操作身份不符。')
        link=self.ledger.prepare_operation(pid,rid,call_id,sub_index=0,envelope=command)
        if link['status']!='settled':
            self.ledger.dispatch_operation(pid,rid,link['id'])
            try:
                receipt=self.bridge.commands.submit(command,origin='agent');self.ledger.settle_operation(pid,rid,link['id'],receipt)
            except Exception:
                self.ledger.mark_operation_unknown(pid,rid,link['id'])
                return self.bridge._result(name,'unknown',code='AGENT_RECONCILIATION_REQUIRED',message='原生成操作已派发，先核对原回执，不重新生成。',operation=command['operationId'])
        else:receipt=link['receipt']
        return self.receipt_result(pid,rid,run,name,command,link,receipt)

    def receipt_result(self,pid,rid,run,name,command,link,receipt):
        if receipt['outcome']=='rejected':return self.bridge._result(name,'rejected',code=receipt['error']['code'],message=receipt['error']['message'],operation=command['operationId'])
        if name=='creation_submit':return self.submission_result(pid,rid,run,command,link,receipt)
        require(receipt['outcome']=='applied','AGENT_RECORD_MISMATCH','配置或参考操作不能接受新任务。')
        nid=receipt['location']['nodeId'];version=receipt['location']['resultVersionId']
        return self.bridge._result(name,data=dict(nodeId=nid,resultVersionId=version,detailRef=link['id']),operation=command['operationId'],
            location=dict(nodeId=nid,resultVersionId=version,assetId=None) if name=='node_select_result' else None)

    def submission_result(self,pid,rid,run,command,link,receipt,*,wait_result=None):
        require(receipt['outcome']=='accepted' and len(receipt['jobIds'])==1,'AGENT_RECORD_MISMATCH','正式提交必须返回唯一 Job。')
        with self.ledger.store.transaction() as db:call=self.ledger.store.record(db,rid,link['callId'],'tool_call')
        args=self.bridge.registry.arguments('creation_submit',call['intent']['arguments']);requested=args.get('wait',True)
        self.ledger.link_job(pid,rid,call['id'],command['operationId'],waiting=requested)
        waits=self.waits(rid,call['id'])
        if wait_result is None and waits and waits[0]['state']!='waiting':wait_result=waits[0]['result']
        task=None
        if wait_result:task=wait_result['tasks'][0]
        else:
            try:task=self.bridge.tasks.views(pid,receipt['jobIds'])[0][0]
            except ContractError:pass
        data=dict(nodeId=command['payload']['nodeId'],jobId=receipt['jobIds'][0],submitted=True,waitingRequested=requested,
            detailRef=link['id'],task=task if wait_result is None else None,waitResult=wait_result)
        location=None
        if task and task['outputs']:
            # Fixed Job outputs, never the node's later unrelated selection.
            state=self.bridge.reads.snapshot(pid);node=next((n for n in state['nodes'] if n['id']==data['nodeId']),None)
            output=next((o for o in task['outputs'] if node and o['resultVersionId']==node['currentResultVersionId']),task['outputs'][0])
            location=dict(nodeId=data['nodeId'],resultVersionId=output['resultVersionId'],assetId=output['assetId'])
        result=self.bridge._result('creation_submit',data=data,operation=command['operationId'],location=location)
        return self.bound_submission(run,result)

