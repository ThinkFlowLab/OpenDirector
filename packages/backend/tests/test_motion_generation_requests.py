"""6C: actual provider wire, durable full responses and unpublished candidates."""
from dataclasses import replace
import json
from types import SimpleNamespace

import httpx
import pytest
from opendirector_backend.modules.jobs.executors import Executor,ExecutionInterrupted
from opendirector_backend.modules.motion.candidates import MotionCandidates
from opendirector_backend.modules.motion.generation_run import MotionGenerationRun
from .test_motion import runtime,new_node,query,submit
from .test_motion_stage2 import bind
from .test_motion_generation_inputs import enable_admission,admission
from .test_motion_stage4_outputs import wait
from .test_text_generation import configure
from .test_models import sse
from tests.support.motion_samples import sample
from .motion_author_fixtures import author,canonical


def setup(r,transport,*,parse=True,provider='deepseek'):
    configure(r,provider=provider,name='MiniMax-M3.1-Flash' if provider=='minimax' else 'deepseek-flash')
    pid,nid=new_node(r);bind(r,pid,nid)
    base=query(r,pid,'generation.get',nodeId=nid);spec=base['spec']
    assert submit(r,pid,'generation.save',{'nodeId':nid,'specId':spec['id'],'promptParts':[{'type':'text','text':'制作品牌动画'}],
        **{k:spec[k] for k in ['modelBinding','parameterSchemaKey','parameters']}},base['expectedVersions'])['outcome']=='applied'
    enable_admission(r);r.models.adapter.transport=transport;captured={};files=MotionCandidates(r.projects,r.assets.files)
    def execute(context):
        run=MotionGenerationRun(context,r.models,files,credentials=r.generation.credentials)
        run.request(r.generation.credentials(context.snapshot))
        if parse:captured['bundle']=run.parse()
        # The following stages have not been registered; keep the candidate private.
        raise ExecutionInterrupted()
    def never(_):raise AssertionError('Request-stage tests do not resume model generation')
    r.jobs.executors._profiles['local.motion.generate']=Executor('local.motion.generate','1.0',('generation',),
        {'cancel':False,'reconcile':False,'resumeModes':['continue_motion']},execute,resume=never)
    r.jobs.start();receipt=admission(r,pid,nid);assert receipt['outcome']=='accepted',receipt
    job=wait(r,pid,receipt['jobIds'][0],{'interrupted','failed','succeeded'})
    return pid,nid,job,files,captured


@pytest.mark.parametrize('wrapper',['plain','fence','bom'])
def test_complete_response_is_frozen_and_candidate_never_publishes(runtime,wrapper):
    r=runtime;bundle=canonical(sample('chart'));text=json.dumps(author(bundle),ensure_ascii=False)
    if wrapper=='fence':text='```json\n'+text+'\n```'
    if wrapper=='bom':text='\ufeff '+text
    seen=[]
    pid,nid,job,files,captured=setup(r,httpx.MockTransport(lambda request:(seen.append(json.loads(request.content)) or sse(text))))
    assert job['status']=='interrupted',job
    state=r.projects.read(pid);snapshot=state['inputSnapshots'][0];cp=job['checkpoint']['motionGeneration']
    assert captured['bundle']==bundle and not state['assets'] and not state['resultVersions']
    assert cp['stage']=='checking' and len(cp['rounds'])==1 and cp['rounds'][0]['state']=='completed'
    assert cp['rounds'][0]['response']['token']==cp['rounds'][0]['requestId']
    assert cp['rounds'][0]['usage']=={'inputTokens':None,'outputTokens':None,'contentBytes':len(text.encode('utf-8'))}
    assert seen[0]['max_tokens']==131072 and seen[0]['stream_options']=={'include_usage':True}
    assert seen[0]['thinking']=={'type':'enabled'} and seen[0]['reasoning_effort']=='max'
    assert cp['rounds'][0]['budget']['imageCount']==0
    assert seen[0]['messages'][0]['role']=='system' and '制作品牌动画' in json.dumps(seen[0],ensure_ascii=False)
    ctx=SimpleNamespace(project_id=pid,job_id=job['id'],snapshot=snapshot)
    assert files.completed(ctx,cp['rounds'][0])[0]==cp['rounds'][0]
    assert json.loads(files.read(pid,job['id'],cp['candidate']))==bundle


@pytest.mark.parametrize('text,finish,code',[
    ('','stop','MODEL_OUTPUT_EMPTY'),('  ','stop','MODEL_OUTPUT_EMPTY'),
    ('{"source":','stop','MOTION_PACKAGE_INVALID'),
    ('说明文字\n{}','stop','MOTION_PACKAGE_INVALID'),
    ('[]','stop','MOTION_PACKAGE_INVALID'),
    ('{}','length','MOTION_OUTPUT_PARTIAL_LIMIT'),('','length','MOTION_OUTPUT_EMPTY_LIMIT'),
])
def test_empty_truncated_or_nonpackage_outputs_preserve_original_results(runtime,text,finish,code):
    r=runtime;pid,_,job,_,_=setup(r,httpx.MockTransport(lambda _:sse(text,finish)))
    assert job['status']=='failed' and job['error']['code']==code,job
    assert job['checkpoint']['motionGeneration']['rounds'][0]['state']=='completed'
    state=r.projects.read(pid);assert not state['assets'] and not state['resultVersions']


@pytest.mark.parametrize('status,state,task',[(400,'rejected','failed'),(503,'unknown','interrupted')])
def test_definitive_rejection_and_unknown_delivery_are_not_confused(runtime,status,state,task):
    r=runtime;calls=[]
    def response(request):calls.append(request);return httpx.Response(status,json={'error':{'message':'controlled upstream'}})
    pid,_,job,_,_=setup(r,httpx.MockTransport(response))
    assert job['status']==task and len(calls)==1,job
    assert job['checkpoint']['motionGeneration']['rounds'][0]['state']==state
    assert not query(r,pid,'job.get',jobId=job['id'])['task']['actions']['resume']['available']
    assert not r.projects.read(pid)['assets']


def test_minimax_uses_its_registered_wire_length_field(runtime):
    seen=[];bundle=sample('brand')
    bundle=canonical(bundle)
    _,_,job,_,captured=setup(runtime,httpx.MockTransport(lambda request:(seen.append(json.loads(request.content)) or sse(json.dumps(author(bundle))))),provider='minimax')
    assert job['status']=='interrupted' and captured['bundle']==bundle
    assert seen[0]['max_completion_tokens']==131072 and 'max_tokens' not in seen[0]
    assert seen[0]['thinking']=={'type':'adaptive'} and seen[0]['reasoning_effort']=='max'


def test_reasoning_token_rate_does_not_trigger_project_snapshots_per_delta(runtime,monkeypatch):
    r=runtime;reads=[];original=r.jobs.running_job
    def observed(context):reads.append(context.job_id);return original(context)
    monkeypatch.setattr(r.jobs,'running_job',observed)
    reasoning='data: '+json.dumps({'choices':[{'index':0,'delta':{'reasoning_content':'思考'}}]})+'\n\n'
    final=sse(json.dumps(author(sample('brand')))).content.decode('utf-8')
    def response(_):return httpx.Response(200,headers={'Content-Type':'text/event-stream'},text=reasoning*1000+final)
    _,_,job,_,captured=setup(r,httpx.MockTransport(response))
    assert job['status']=='interrupted' and captured['bundle']==canonical(sample('brand')),job
    assert len(reads)<100,'流式检查应按时间协作停止，不能按每个思考 token 复制工程。'
