"""Real regressions: image payload inflation, frozen controls and truncation loops."""
from copy import deepcopy
import json

import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.motion.generation_contract import configuration
from opendirector_backend.modules.motion.generation_run import MotionGenerationRun
from opendirector_backend.modules.motion.request_policy import request_policy
from .test_motion import runtime
from .test_motion_generation_publication import prepare,start
from .test_motion_stage4_outputs import wait
from .test_models import sse


def connection(provider='minimax',name='MiniMax-M3.1-Flash'):
    return dict(providerId=provider,modelName=name,url='https://api.minimax.io/v1' if provider=='minimax' else 'https://api.deepseek.com')


def run_for(config):
    run=object.__new__(MotionGenerationRun)
    run.fixed=configuration({},working_document={'id':'00000000-0000-4000-8000-000000000001','revision':1},
        font_fingerprint='sha256:'+'a'*64,model=config)
    return run


def test_image_bytes_are_not_text_tokens_and_original_payload_is_unchanged():
    config=connection();run=run_for(config)
    payload=[{'role':'user','content':[{'type':'text','text':'参考真实界面'},
        {'type':'image_url','image_url':{'url':'data:image/png;base64,'+'a'*2000000}}]}]
    before=deepcopy(payload);total,detail=run.request_budget(payload,config)
    assert detail['imageTokens']==5000 and detail['requestBytes']>2000000
    assert total==detail['textTokens']+5000 and total<24000
    assert payload==before and 'heuristic' in detail['imageEstimateSource']


def test_transport_text_and_visual_budgets_fail_independently():
    config=connection();run=run_for(config)
    with pytest.raises(ContractError,match='MOTION_CONTEXT_BUDGET'):
        run.request_budget([{'role':'user','content':'a'*129000}],config)
    many=[{'type':'image_url','image_url':{'url':'data:image/png;base64,a'}} for _ in range(26)]
    with pytest.raises(ContractError,match='MOTION_CONTEXT_BUDGET'):
        run.request_budget([{'role':'user','content':many}],config)
    run.fixed['requestPolicy']['maxRequestBytes']=4096
    with pytest.raises(ContractError,match='MOTION_REQUEST_BYTES'):
        run.request_budget([{'role':'user','content':'a'*100}],config)


def test_unreviewed_endpoint_or_model_does_not_inherit_thinking_or_visual_estimates():
    config=connection();config['url']='https://custom.example/v1'
    assert request_policy(config)['thinking'] is None
    run=run_for(config)
    with pytest.raises(ContractError,match='MOTION_VISION_ESTIMATE_UNKNOWN'):
        run.request_budget([{'role':'user','content':[{'type':'image_url','image_url':{'url':'data:image/png;base64,a'}}]}],config)
    assert request_policy(connection(name='MiniMax-M3'))['thinking']=='enabled'
    assert request_policy(connection(name='unknown'))['reasoningEffort'] is None
    assert run_for(config).fixed['limits']['maxInputTokens']==128000
    assert run_for(connection()).fixed['limits']['maxInputTokens']==128000


def test_picture_arity_diagnostic_identifies_the_call_and_missing_resource_alias():
    from opendirector_backend.modules.motion.program import read_source
    with pytest.raises(ContractError) as error:
        read_source('export default function motion(api) {api.background("transparent");api.image("logo",0,0,160,160);}')
    assert error.value.path=='/source/calls/1'
    assert 'api.image' in error.value.message and 'resourceName' in error.value.message


def test_official_m4_freezes_quality_budget_with_required_thinking():
    config=connection(name='MiniMax-M4');run=run_for(config);policy=run.fixed['requestPolicy']
    assert policy['thinking']=='adaptive' and policy['reasoningEffort']=='max'
    assert run.fixed['limits']['maxOutputTokens']==131072 and run.fixed['limits']['maxRequests']==6
    assert run.fixed['limits']['maxTotalTokens']==800000
    assert run.fixed['limits']['maxInputTokens']==128000 and policy['imageTokens']==5000
    config['url']='https://custom.example/v1'
    assert request_policy(config)['thinking'] is None and request_policy(config)['reasoningEffort'] is None


@pytest.mark.parametrize('body,code',[('','MOTION_OUTPUT_EMPTY_LIMIT'),('{"source":','MOTION_OUTPUT_PARTIAL_LIMIT')])
def test_truncation_does_not_resend_same_candidate_or_publish(runtime,body,code):
    calls=[]
    def response(request):calls.append(json.loads(request.content));return sse(body,'length')
    r=runtime;pid,nid,_,_=prepare(r,response);jid,_=start(r,pid,nid)
    job=wait(r,pid,jid,{'succeeded','failed','interrupted'})
    assert job['status']=='failed' and job['error']['code']==code,job
    assert len(calls)==len(job['checkpoint']['motionGeneration']['rounds'])==1
    assert not r.projects.read(pid)['resultVersions']
    assert job['checkpoint']['motionGeneration']['rounds'][0]['usage']['contentBytes']==len(body.encode())


@pytest.mark.parametrize('config',[connection(name='MiniMax-M4'),connection(),connection(name='MiniMax-M3'),connection('deepseek','deepseek-flash'),connection('deepseek','deepseek-v4-pro')])
def test_shared_quality_allocation_and_real_provider_wire(config):
    import asyncio
    from opendirector_backend.modules.models.provider import OpenAIChatAdapter,builtin_providers
    from opendirector_backend.modules.assistant.context_budget import ContextBudget
    run=run_for(config);limits=run.fixed['limits'];seen=[]
    assert limits['maxInputTokens']==128000 and limits['maxOutputTokens']==131072
    assert limits['maxTotalTokens']==800000 and limits['requestTimeoutSeconds']==1800 and limits['taskTimeoutSeconds']==6000
    budget=ContextBudget(config,working_tokens=limits['maxInputTokens'],output_tokens=limits['maxOutputTokens'])
    assert budget.measure([])['outputTokenReserve']==131072
    assert ContextBudget(config).measure([])['outputTokenReserve']==16384
    config={**config,'apiKey':'controlled-test-only'}
    def respond(request):
        seen.append((json.loads(request.content),request.extensions['timeout']))
        return sse('{}')
    adapter=OpenAIChatAdapter(builtin_providers(),httpx.MockTransport(respond))
    async def consume(**kwargs):return [part async for part in adapter.stream(config,[dict(role='user',content='test')],**kwargs)]
    asyncio.run(consume(output_tokens=limits['maxOutputTokens'],request_policy=run.fixed['requestPolicy']))
    asyncio.run(consume())
    length='max_completion_tokens' if config['providerId']=='minimax' else 'max_tokens'
    assert seen[0][0][length]==131072 and seen[0][1]['read']==1800
    assert seen[1][0][length]==16384 and seen[1][1]['read']==90
    assert 'thinking' not in seen[1][0] and 'reasoning_effort' not in seen[1][0]
    with pytest.raises(ContractError,match='MODEL_OUTPUT_BUDGET_INVALID'):
        asyncio.run(consume(output_tokens=131072))


def test_unknown_service_never_inherits_unverified_output_capacity():
    from opendirector_backend.modules.models.context_window import reviewed_output_limit
    config=connection(name='MiniMax-M4');config['url']='https://custom.example/v1'
    run=run_for(config)
    assert run.fixed['limits']['maxOutputTokens']==reviewed_output_limit(config)==16384
    assert run.fixed['limits']['maxInputTokens']==128000


def test_cumulative_budget_counts_reasoning_with_output_and_reserves_missing_usage():
    from opendirector_backend.modules.motion.generation_contract import require_generation_budget
    config=run_for(connection(name='MiniMax-M4')).fixed
    rows=[dict(estimatedInputTokens=96000,usage=dict(inputTokens=96000,outputTokens=None)) for _ in range(3)]
    state=dict(elapsedMilliseconds=0,rounds=rows)
    require_generation_budget(state,config)
    config['limits']['maxTotalTokens']=600000
    with pytest.raises(ContractError,match='MOTION_GENERATION_BUDGET'):require_generation_budget(state,config)


def test_enlarged_motion_output_is_reserved_before_input_admission(monkeypatch):
    from opendirector_backend.modules.assistant.context_budget import ContextBudget
    monkeypatch.setattr('opendirector_backend.modules.assistant.context_budget.context_window',
        lambda _:dict(tokens=150000,counter='utf8-upper-bound',source='controlled-small-window',imageTokens=None))
    config=connection(name='MiniMax-M4');run=run_for(config)
    assert ContextBudget(config).input_limit==125424
    with pytest.raises(ContractError,match='MOTION_CONTEXT_BUDGET'):
        run.request_budget([dict(role='user',content='a'*12000)],config)
    _,detail=run.request_budget([dict(role='user',content='a'*1000)],config)
    assert detail['inputTokenLimit']==10736
