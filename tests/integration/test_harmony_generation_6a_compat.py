"""Retained configuration and real legacy text Job behavior across assembly change."""

from tests.support.artifacts import artifact_directory
import asyncio
from dataclasses import replace
import json
from pathlib import Path
from uuid import uuid4

import httpx
from opendirector_local.bootstrap import create_runtime
from opendirector_local.harmony_paths import HarmonyApplicationPaths
from opendirector_backend.modules.models.provider import builtin_providers,ProviderRegistry
from opendirector_backend.modules.models.text_generation import text_adapters
from tests.integration.test_harmony_agent_5c import product_host
from tests.integration.test_model_generation_closure import MODELS
from tests.integration.test_text_generation_transport import target,submission
from tests.integration.test_task_closure import query,eventually
from tests.e2e.test_agent_web import sse

ROOT=Path(__file__).resolve().parents[2]


def test_original_four_kind_configurations_and_legacy_text_jobs_are_retained(tmp_path,monkeypatch):
    # Seed legitimate settings through the original public model service. Some
    # retained models predate the temporary Harmony text-only assembly.
    files=tmp_path/'files';cache=tmp_path/'cache';files.mkdir();cache.mkdir()
    paths=HarmonyApplicationPaths(files,cache)
    seed=create_runtime(paths=paths)
    def action(**values):
        if values['action']=='save':values['testToken']=None
        return asyncio.run(seed.models.action(dict(contractVersion=1,operationId=str(uuid4()),expectedRevision=seed.models.listing()['revision'],**values)))
    try:
        for kind,(provider,name,*_) in MODELS.items():
            action(action='save',config=dict(id=None,kind=kind,providerId=provider,modelName=name,keyAction='replace',apiKey='closure-'+kind+'-key'))
        result=action(action='save',config=dict(id=None,kind='text',providerId='minimax',modelName='MiniMax-M3.1-Flash',keyAction='replace',apiKey='retained-fake-key'))
        action(action='default',id=result['catalog']['models'][-1]['id'])
        before=seed.models.listing();credentials={m['id']:seed.models.config(m['id']) for m in before['models']}
    finally:
        seed.agent_engine.close();seed.jobs.stop();seed.archives.close();seed.processes.shutdown();seed.projects.close_all()

    import opendirector_local.harmony_workbench as product
    normal=product.create_runtime
    def old_text_assembly(**kwargs):
        # Freeze the prior assembly restrictions only, while sharing all real
        # storage, executors and task behavior. Never a product runtime switch.
        kwargs['providers']=ProviderRegistry(replace(p,kinds=('text',),kind_urls=()) for p in builtin_providers().providers.values())
        kwargs['generation_adapters']=lambda models,jobs:tuple(replace(a,input_kinds=('text',),model_inputs=lambda c:['text']) for a in text_adapters(models))
        from opendirector_backend.modules.assistant.tools import DEFINITIONS
        kwargs['tool_names']=[d[0] for d in DEFINITIONS if d[0] not in {'audio_voices','web_search','web_read','asset_import_url'}]
        kwargs['node_create_kinds']={'text','image','video','audio'}
        return normal(**kwargs)
    requests=[];slow=[False]
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            while slow[0]:
                yield ('data: '+json.dumps({'choices':[{'delta':{'content':'等待关闭。'}}]})+'\n\n').encode()
                await asyncio.sleep(.05)
            yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
    def respond(body):
        requests.append(body)
        return httpx.Response(200,headers={'content-type':'text/event-stream'},stream=Stream()) if slow[0] else sse('原版文本成果保持。')
    with monkeypatch.context() as old:
        old.setattr(product,'create_runtime',old_text_assembly)
        with product_host(tmp_path,respond) as (r,c,link):
            assert c.model_list()['models']==before['models']
            pid=c.enter_workspace()['workspace']['projectId'];model=next(m for m in before['models'] if m['providerId']=='deepseek')
            nid=target(c,pid,model,'旧版本完成的文本任务');command=submission(c,pid,nid)
            receipt=c.submit(command);jid=receipt['jobIds'][0]
            completed=eventually(lambda:query(c,pid,'job.get',jobId=jid),lambda d:d['task']['job']['status']=='succeeded')
            assert completed['inputSnapshot']['configuration']['model']['inputKinds']==['text']
            slow[0]=True;waiting=target(c,pid,model,'旧版本提交中断的文本任务')
            pending_command=submission(c,pid,waiting);pending_receipt=c.submit(pending_command);pending_id=pending_receipt['jobIds'][0]
            eventually(lambda:len(requests),lambda n:n==2)
            eventually(lambda:query(c,pid,'job.get',jobId=pending_id),lambda d:d['task']['job']['submission']['state']=='accepted')
            state=c.snapshot(pid)
    slow[0]=False;count=len(requests)
    with product_host(tmp_path,respond) as (r,c,link):
        assert len(requests)==count
        catalog=c.model_list()
        assert catalog['revision']==before['revision'] and catalog['models']==before['models']
        assert catalog['defaultModelIds']==before['defaultModelIds']
        assert {m['id']:r.models.config(m['id']) for m in before['models']}==credentials
        c.enter_workspace(pid)
        reopened=query(c,pid,'job.get',jobId=jid)
        assert reopened['changeCursor']>=completed['changeCursor']
        assert {k:v for k,v in reopened.items() if k!='changeCursor'}=={k:v for k,v in completed.items() if k!='changeCursor'}
        pending=query(c,pid,'job.get',jobId=pending_id)['task']
        assert pending['job']['status']=='interrupted' and pending['job']['submission']['state']=='accepted'
        assert not pending['actions']['resume']['available']
        assert c.submit(command)==receipt and c.submit(pending_command)==pending_receipt
        assert len(requests)==count and len(c.snapshot(pid)['jobs'])==2
        for key in ['assets','resultVersions','generationSpecs','inputSnapshots','nodes']:
            assert c.snapshot(pid)[key]==state[key]
        assert {a.kind for a in r.generation.adapters.values()}=={'text','image','video','audio','motion'}
        from opendirector_backend.modules.assistant.tools import ToolRegistry
        assert r.agent_tools.registry.describe()==ToolRegistry(r.nodes.catalog).describe()
    (artifact_directory('harmony-6a')/'retained-configuration-jobs.json').write_text(json.dumps(dict(passed=True,deviceExecuted=False,retainedModels=len(before['models']),fourKindDefaultsPreserved=True,credentialsPreserved=True,completedJobPreserved=True,legacyInputKinds=['text'],interruptedSubmissionState='accepted',incompleteOriginalJobNotResubmitted=True,modelRequestsBefore=count,modelRequestsAfter=len(requests)),indent=2)+'\n')
