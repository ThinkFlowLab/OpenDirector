"""Fixed, explicitly invoked 3B checks over the real ledger and public commands.

This is a validation composition, not a model, arbitrary tool API, or Agent loop.
All created sessions and nodes are labelled; no existing node is modified.
"""
from copy import deepcopy
from threading import Lock
from uuid import UUID, uuid4, uuid5

from opendirector_contracts import ContractError
from opendirector_connection.discovery import read_private_json
from opendirector_backend.modules.assistant.recovery import Reconciler
from opendirector_backend.modules.assistant.rules import require
from opendirector_backend.modules.assistant.tool_bridge import ToolBridge
from opendirector_backend.modules.projects.service import utc_now
from .platform import PrivatePosixHostPlatform


FIRST = '3B 验收第一版正文\n正式文本、中文与 emoji 🎬。'
SECOND = '3B 验收第二版正文\n保留第一版，核对当前内容与公共回执。'


class LostValidationResponse:
    """Drop only this fixed check's first response after a real commit."""
    def __init__(self, commands):
        self.commands, self.submissions = commands, 0

    def __getattr__(self, name):
        return getattr(self.commands, name)

    def submit(self, command, **kwargs):
        self.submissions += 1
        self.commands.submit(command, **kwargs)
        raise OSError('Controlled 3B response loss after public commit')


class AgentValidation:
    def __init__(self, runtime):
        self.runtime = runtime
        self.ledger = runtime.assistant
        from .harmony import BASIC_AGENT_TOOLS
        from opendirector_backend.modules.assistant.tools import ToolRegistry
        self.bridge = ToolBridge(self.ledger,runtime.queries,runtime.commands,runtime.assets,runtime.nodes,
            registry=ToolRegistry(runtime.nodes.catalog,tool_names=BASIC_AGENT_TOOLS,node_create_kinds={'text'}))
        self.root = runtime.paths.application_paths().data / 'validation' / 'agent-3b'
        self.platform = PrivatePosixHostPlatform()
        self.lock = Lock()

    def identity(self, value):
        return self.runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id', value)

    def input(self, value):
        require(isinstance(value, dict) and set(value)=={'contractVersion','projectId','requestId'}
                and type(value['contractVersion']) is int and value['contractVersion']==1,
                'INVALID_ARGUMENT', 'Use contractVersion, projectId and requestId for fixed 3B checks')
        self.identity(value['projectId']); self.identity(value['requestId'])
        self.ledger._project(value['projectId'])
        return value['projectId'], value['requestId']

    def path(self, pid, request_id):
        return self.root / pid / (request_id + '.json')

    def save(self, report):
        self.platform.write_private(self.path(report['projectId'], report['requestId']), report)
        self.platform.write_private(self.root / report['projectId'] / 'latest.json',
                                    dict(requestId=report['requestId']))

    def read(self, pid):
        self.identity(pid); self.ledger._project(pid)
        latest = self.root / pid / 'latest.json'
        report = None
        if latest.exists():
            request_id = read_private_json(latest)['requestId']; self.identity(request_id)
            report = read_private_json(self.path(pid, request_id))
            require(report['projectId']==pid, 'AGENT_RECORD_MISMATCH', '3B report belongs to another project')
            report = self.resolved(report)
        runs=[]
        for rid in report['runIds'] if report else []:
            runs.append(self.ledger.query(dict(contractVersion=1,projectId=pid,query='agent.run.get',payload=dict(runId=rid)))['run'])
        # Paging stays on the ordinary Agent query endpoint; no giant record dump.
        artifacts=[]
        for item in report['artifacts'] if report else []:
            preview=dict(nodeId=item['nodeId'],versions=[])
            for key in ('firstVersionId','secondVersionId'):
                if item.get(key):
                    data, *_ = self.bridge.reads.history(pid,dict(mode='detail',nodeId=item['nodeId'],resultVersionId=item[key]),2048)
                    preview['versions'].append(dict(resultVersionId=data['result']['resultVersionId'],
                        assetId=data['asset']['assetId'],assetStatus=data['assetStatus'],content=data['content']))
            artifacts.append(preview)
        return dict(stage='3B', projectId=pid, toolCatalog=self.bridge.registry.describe(), report=report, runs=runs,
                    persistedArtifacts=artifacts,
                    productionAgentExecutionEnabled=False, liveModelRequests=0)

    def resolved(self, report):
        """Find acceptance after a crash between ledger commit and report update; never execute."""
        report=deepcopy(report)
        with self.ledger.store.transaction() as db:
            for admission in report['admissions']:
                row=db.execute('SELECT id FROM runs WHERE project_id=? AND request_id=?',
                    (report['projectId'],admission['requestId'])).fetchone() if db else None
                if row and row['id'] not in report['runIds']:report['runIds'].append(row['id'])
        return report

    def records(self, pid, rid, kind):
        result=[]; after=0
        while True:
            page=self.ledger.query(dict(contractVersion=1,projectId=pid,query='agent.run.records',
                                        payload=dict(runId=rid,kind=kind,after=after,limit=100)))
            result.extend(page['items'])
            if page['nextCursor'] is None:return result
            after=page['nextCursor']

    def start(self, report, mode='write'):
        pid=report['projectId']
        session=self.ledger.create_session(pid,'3B 固定受控验收 · '+mode)
        report['sessionIds'].append(session['sessionId'])
        request_id=str(uuid5(UUID(report['requestId']),'admission/'+str(len(report['sessionIds']))))
        report['admissions'].append(dict(requestId=request_id,sessionId=session['sessionId']))
        self.save(report)
        run=self.ledger.accept(dict(contractVersion=1,projectId=pid,sessionId=session['sessionId'],requestId=request_id,
                    text='3B 固定受控工具验收；不调用真实模型。',references=[],previousRunId=None),
                    model=dict(modelId=str(uuid4()),connectionId=str(uuid4()),modelRevision=1,
                               providerId='deepseek',modelName='3B-controlled-no-network'),
                    tool_catalog=self.bridge.registry.binding(),
                    authorization=dict(mode=mode,toolNames=self.bridge.registry.binding()['toolNames']),origin='internal')
        report['runIds'].append(run['runId']);self.save(report)
        return self.ledger.transition(pid,run['runId'],'running',expected_revision=run['revision'])

    def pending(self, pid, run, name, args):
        import json
        step=self.ledger.begin_model(pid,run['runId'],dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],
                                         toolCatalogVersion=self.bridge.registry.binding()['version']))
        return self.ledger.complete_model(pid,run['runId'],step['id'],
                    response=dict(text='',reasoning='',providerFields={'validation':'3B-controlled-no-network'},usage={}),
                    tools=[dict(providerCallId=str(uuid4()),name=name,arguments=json.dumps(args,ensure_ascii=False),
                                basisRefs=self.bridge.registry.basis_refs(args))])[0]

    def invoke(self, pid, run, name, args=None, *, bridge=None):
        call=self.pending(pid,run,name,args or {})
        return call,(bridge or self.bridge).execute(pid,run['runId'],call['id'])

    def finish(self, pid, run):
        return self.ledger.finish(pid,run['runId'],status='succeeded',completion='complete',
                                  summary='3B 固定受控验收完成；未请求真实模型。')

    def checked(self, report, name, condition):
        require(bool(condition), 'AGENT_VALIDATION_FAILED', '3B check failed: '+name)
        report['checks'].append(dict(name=name,status='passed'));self.save(report)

    def run(self, value):
        pid, request_id=self.input(value)
        require(self.lock.acquire(blocking=False),'AGENT_VALIDATION_BUSY','3B 检查正在执行，请读取原记录。')
        try:
            path=self.path(pid,request_id)
            if path.exists():
                # Repeated HTTP submissions never run the suite again, even after a crash.
                return self.read_report(pid,request_id)
            previous=self.read(pid)['report']
            require(previous is None or previous['status'] in {'completed','abandoned'},
                    'AGENT_VALIDATION_PENDING','原 3B 检查尚未结算，请先读取并显式核对。')
            self.runtime.publication_check.ensure(pid)
            report=dict(stage='3B',projectId=pid,requestId=request_id,status='running',passed=False,
                startedAt=utc_now(),finishedAt=None,sessionIds=[],runIds=[],admissions=[],checks=[],artifacts=[],
                controlledInputs=True,liveModelRequests=0,generationJobs=0,userAcceptancePending=True,
                scope='fixed-validation-over-formal-ledger-and-project',failure=None)
            self.save(report)
            try:
                self.suite(report)
                report.update(status='completed',passed=True,finishedAt=utc_now());self.save(report)
            except Exception as error:
                # Preserve unknown calls and committed outputs. Never silently replay/clear them.
                report.update(status='needs_review',failure=getattr(error,'code','AGENT_VALIDATION_FAILED'),finishedAt=utc_now())
                self.save(report)
            return self.read_report(pid,request_id)
        finally:self.lock.release()

    def read_report(self,pid,request_id):
        report=read_private_json(self.path(pid,request_id))
        require(report['projectId']==pid,'AGENT_RECORD_MISMATCH','3B report project mismatch')
        return dict(stage='3B',projectId=pid,report=report,toolCatalog=self.bridge.registry.describe(),
                    liveModelRequests=0,productionAgentExecutionEnabled=False)

    def suite(self, report):
        pid=report['projectId'];run=self.start(report);rid=run['runId']
        catalog=self.bridge.registry.describe()
        from .harmony import BASIC_AGENT_TOOLS
        self.checked(report,'capability-catalog',tuple(t['name'] for t in catalog['tools'])==BASIC_AGENT_TOOLS and
                     next(t for t in catalog['tools'] if t['name']=='node_create')['inputSchema']['properties']['kind']['enum']==['text'])
        _,overview=self.invoke(pid,run,'project_overview')
        self.checked(report,'project-overview',overview['status']=='succeeded' and overview['data']['projectId']==pid)
        call,made=self.invoke(pid,run,'node_create',dict(kind='text',title='3B 验收文本 · '+report['requestId'][:8]))
        require(made['status']=='succeeded','AGENT_VALIDATION_FAILED','Cannot create formal validation node')
        nid=made['location']['nodeId']
        report['artifacts'].append(dict(nodeId=nid,firstVersionId=None,secondVersionId=None));self.save(report)
        original=deepcopy(self.runtime.projects.read(pid))
        again=self.bridge.execute(pid,rid,call['id'])
        self.checked(report,'node-create-idempotency',again==made and self.runtime.projects.read(pid)==original)
        _,first=self.invoke(pid,run,'text_save',dict(nodeId=nid,basisRef=made['basisRef'],text=FIRST))
        require(first['status']=='succeeded','AGENT_VALIDATION_FAILED','Cannot save first formal text')
        report['artifacts'][0]['firstVersionId']=first['location']['resultVersionId'];self.save(report)
        _,read=self.invoke(pid,run,'node_read',dict(nodeId=nid))
        self.checked(report,'node-read',read['status']=='succeeded' and read['data']['content']['text']==FIRST)
        call,second=self.invoke(pid,run,'text_save',dict(nodeId=nid,basisRef=read['basisRef'],text=SECOND))
        require(second['status']=='succeeded','AGENT_VALIDATION_FAILED','Cannot save second formal text')
        report['artifacts'][0]['secondVersionId']=second['location']['resultVersionId'];self.save(report)
        original=deepcopy(self.runtime.projects.read(pid))
        self.checked(report,'text-save-idempotency',self.bridge.execute(pid,rid,call['id'])==second and self.runtime.projects.read(pid)==original)
        _,stale=self.invoke(pid,run,'text_save',dict(nodeId=nid,basisRef=read['basisRef'],text='此过期正文不得保存'))
        self.checked(report,'stale-basis-rejected',stale['status']=='rejected' and stale['error']['code']=='VERSION_CONFLICT' and self.runtime.projects.read(pid)==original)
        _,found=self.invoke(pid,run,'node_search',dict(search='3B 验收文本 · '+report['requestId'][:8],kind='text'))
        self.checked(report,'node-search',any(n['nodeId']==nid for n in found['data']['items']))
        _,history=self.invoke(pid,run,'node_history',dict(mode='list',nodeId=nid))
        _,old=self.invoke(pid,run,'node_history',dict(mode='detail',nodeId=nid,resultVersionId=first['location']['resultVersionId']))
        self.checked(report,'node-history',len(history['data']['items'])==2 and old['data']['content']['text']==FIRST)
        _,historic_write=self.invoke(pid,run,'text_save',dict(nodeId=nid,basisRef=old['basisRef'],text='历史依据不得覆盖'))
        self.checked(report,'historical-basis-rejected',historic_write['status'] in {'rejected','failed'} and self.runtime.projects.read(pid)==original)
        _,assets=self.invoke(pid,run,'asset_search',dict(search='3B 验收文本 · '+report['requestId'][:8],kind='text'))
        self.checked(report,'asset-search',len(assets['data']['items'])==2)
        for item in assets['data']['items']:
            _,asset=self.invoke(pid,run,'asset_read',dict(assetId=item['assetId']))
            require(asset['status']=='succeeded' and asset['data']['content']['text'] in {FIRST,SECOND},
                    'AGENT_VALIDATION_FAILED','Formal asset text mismatch')
        self.checked(report,'asset-read',True)
        for name,args in [('node_create',dict(kind='image')),('web_search',dict(query='should never reach network'))]:
            _,out=self.invoke(pid,run,name,args)
            self.checked(report,'unavailable-'+name,out['status']=='rejected' and out['error']['code']=='AGENT_TOOL_UNAVAILABLE' and self.runtime.projects.read(pid)==original)
        links=self.records(pid,rid,'operation_link')
        self.checked(report,'formal-operation-receipts',len(links)==4 and all(link['status']=='settled' and
            self.runtime.commands.operation(dict(contractVersion=1,projectId=pid,query='operation.get',payload=dict(operationId=link['operationId'])))['receipt']==link['receipt'] for link in links))
        self.finish(pid,run)
        readonly=self.start(report,'read');before=deepcopy(self.runtime.projects.read(pid))
        _,out=self.invoke(pid,readonly,'node_create',dict(kind='text'))
        self.checked(report,'readonly-authorization',out['status']=='rejected' and out['error']['code']=='AGENT_TOOL_SCOPE' and self.runtime.projects.read(pid)==before)
        self.finish(pid,readonly)
        lost_run=self.start(report);dropped=LostValidationResponse(self.runtime.commands)
        bridge=ToolBridge(self.ledger,self.runtime.queries,dropped,self.runtime.assets,self.runtime.nodes,registry=self.bridge.registry)
        lost_call,unknown=self.invoke(pid,lost_run,'node_create',dict(kind='text',title='3B 回执核对 · '+report['requestId'][:8]),bridge=bridge)
        self.checked(report,'unknown-result-retained',unknown['status']=='unknown' and dropped.submissions==1)
        before=deepcopy(self.runtime.projects.read(pid))
        self.checked(report,'unknown-not-replayed',bridge.execute(pid,lost_run['runId'],lost_call['id'])==unknown and dropped.submissions==1 and self.runtime.projects.read(pid)==before)
        # Explicit fixed check: interrupt this run only, then use the existing reconciler.
        self.ledger.request_stop(pid,lost_run['runId'])
        self.ledger.park_unowned_run(pid,lost_run['runId'])
        recovered=Reconciler(self.ledger,bridge).reconcile(pid,lost_run['runId'])
        settled=self.records(pid,lost_run['runId'],'operation_link')
        self.checked(report,'original-receipt-reconciliation',recovered['run']['status']=='stopped' and
                     all(l['status']=='settled' for l in settled) and dropped.submissions==1 and self.runtime.projects.read(pid)==before)
        report['artifacts'].append(dict(nodeId=settled[0]['receipt']['location']['nodeId'],purpose='unknown-response-reconciliation'))
        self.checked(report,'ledger-events',all(self.ledger.query(dict(contractVersion=1,projectId=pid,query='agent.run.events',
                     payload=dict(runId=r,after=0,limit=100)))['events'] for r in report['runIds']))

    def reconcile(self,value):
        pid,request_id=self.input(value)
        require(self.lock.acquire(blocking=False),'AGENT_VALIDATION_BUSY','3B 检查仍在执行，请稍后核对。')
        try:
            report=self.resolved(read_private_json(self.path(pid,request_id)))
            if report['status'] in {'completed','abandoned'}:return self.read_report(pid,request_id)
            for rid in report['runIds']:
                with self.ledger.store.transaction() as db:run=self.ledger.store.run(db,pid,rid)
                if run['status'] in {'queued','running','waiting_jobs','reconciling','stopping'}:
                    # The mutex excludes the fixed runner; fence this owned check only.
                    self.ledger.request_stop(pid,rid)
                    self.ledger.park_unowned_run(pid,rid)
                if run['status']=='interrupted':self.ledger.request_stop(pid,rid)
                Reconciler(self.ledger,self.bridge).reconcile(pid,rid)
                with self.ledger.store.transaction() as db:current=self.ledger.store.run(db,pid,rid)
                require(current['status'] in {'stopped','succeeded','failed'},'AGENT_VALIDATION_PENDING','原操作尚未确认，保留原检查。')
            report.update(status='abandoned',passed=False,finishedAt=utc_now());self.save(report)
            return self.read_report(pid,request_id)
        finally:self.lock.release()
