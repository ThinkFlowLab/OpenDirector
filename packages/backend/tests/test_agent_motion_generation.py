"""7B: shared generation admission and bounded read over actual motion content."""
from copy import deepcopy
from .test_motion import runtime,new_node,sample,edit,query,working_edit
from .motion_author_fixtures import author
from .test_text_generation import configure
from .test_motion_generation_inputs import enable_admission
from .test_agent_generation import agent,ok,invoke


def test_agent_motion_generation_uses_the_existing_frozen_job(runtime):
    r=runtime;configure(r);enable_admission(r);pid=r.projects.create('步骤七生成')['id'];h=agent(r,pid)
    catalog=ok(h,'generation_catalog',dict(kind='motion'));assert catalog['data']['items']
    made=ok(h,'node_create',dict(kind='motion'));nid=made['location']['nodeId']
    config=ok(h,'generation_get',dict(nodeId=nid))
    ok(h,'generation_save',dict(nodeId=nid,basisRef=config['basisRef'],promptParts=[dict(type='text',text='制作一个动效分镜')],parameters=dict(ratio='16:9',duration=8,resolution='2K')))
    pre=ok(h,'creation_preflight',dict(nodeId=nid));assert pre['data']['executionAvailable'],pre
    result=ok(h,'creation_submit',dict(nodeId=nid,basisRef=pre['basisRef'],wait=False))
    assert result['data']['waitingRequested'] is False
    state=r.projects.read(pid);assert len(state['jobs'])==1
    frozen=state['inputSnapshots'][0];assert frozen['targetNode']['kind']=='motion' and frozen['configuration']['motionGeneration']['output']['width']==2560
    assert state['jobs'][0]['id']==result['data']['jobId']


def test_motion_get_formal_working_and_source_are_separate_and_readonly(runtime):
    r=runtime;pid,nid=new_node(r);first=edit(r,pid,nid,dict(key='save',bundle=sample()))['location']['resultVersionId'];h=agent(r,pid)
    before=deepcopy(r.projects.read(pid));read=ok(h,'motion_get',dict(nodeId=nid));assert read['basisRef'] is None and read['data']['resultVersionId']==first
    assert read['data']['items'][0]['layerId']=='card' and read['data']['durationSeconds']==8
    work=ok(h,'motion_get',dict(nodeId=nid,scope='working'));assert work['basisRef'] and not work['data']['working']['dirty']
    text=ok(h,'motion_get',dict(nodeId=nid,section='source',limit=40));body=text['data']['source']['text'];cursor=text['data']['nextCursor']
    while cursor:
        text=ok(h,'motion_get',dict(nodeId=nid,section='source',limit=4096,cursor=cursor));body+=text['data']['source']['text'];cursor=text['data']['nextCursor']
    assert body==sample()['source'] and r.projects.read(pid)==before
    assert invoke(h,'motion_get',dict(nodeId=nid,cursor=read['data'].get('nextCursor') or 'invalid'))['status']=='failed'


def test_motion_paging_rejects_changed_work_and_other_sections(runtime):
    r=runtime;pid,nid=new_node(r);bundle=sample();bundle['scene']['layers']+=[{**deepcopy(bundle['scene']['layers'][0]),'id':'other','label':'第二层'}]
    bundle['source']=bundle['source'].rsplit('}',1)[0]+' api.rect("other",0,0,10,10,0,"#ffffff"); }'
    edit(r,pid,nid,dict(key='save',bundle=bundle));h=agent(r,pid)
    first=ok(h,'motion_get',dict(nodeId=nid,scope='working',limit=1));cursor=first['data']['nextCursor'];assert cursor
    assert invoke(h,'motion_get',dict(nodeId=nid,section='source',cursor=cursor))['error']['code']=='AGENT_CURSOR_INVALID'
    working_edit(r,pid,nid,dict(key='move',layerId='card',start=0))
    # A real changed work edit invalidates the page evidence.
    working_edit(r,pid,nid,dict(key='transform',layerId='card',pose=dict(x=17,y=20,scale=1,rotation=0)))
    assert invoke(h,'motion_get',dict(nodeId=nid,scope='working',cursor=cursor))['error']['code']=='SNAPSHOT_CHANGED'


def test_invalid_motion_parameter_reports_expected_type_without_coercion(runtime):
    r=runtime;configure(r);enable_admission(r);pid,nid=new_node(r);h=agent(r,pid)
    base=ok(h,'generation_get',dict(nodeId=nid))
    out=invoke(h,'generation_save',dict(nodeId=nid,basisRef=base['basisRef'],parameters=dict(duration='15',ratio='16:9',resolution='2K')))
    assert out['status']=='rejected' and out['error']['code']=='INVALID_PARAMETERS',out
    assert 'duration' in out['error']['message'] and 'integer' in out['error']['message']
    assert not r.projects.read(pid)['jobs']


def test_motion_request_parameter_projection_is_typed_scoped_and_recordable(runtime):
    r=runtime;configure(r);enable_admission(r);pid,nid=new_node(r);h=agent(r,pid)
    registry=h['bridge'].registry;original=registry.describe();before=deepcopy(original)
    descriptors,proof=h['bridge'].generation.request_descriptors(pid,h['run']['runId'],original['tools']);assert not proof
    base=ok(h,'generation_get',dict(nodeId=nid))
    descriptors,proof=h['bridge'].generation.request_descriptors(pid,h['run']['runId'],original['tools'])
    save=next(v for v in descriptors if v['name']=='generation_save');parameters=save['inputSchema']['properties']['parameters']
    assert parameters['properties']['duration']['type']=='integer' and 'required' not in parameters
    assert save['inputSchema']['properties']['nodeId']['enum']==[nid]
    assert proof[0]['basisRef']==base['basisRef'] and registry.describe()==before
    r.nodes.catalog.validate('urn:opendirector:contracts:v1:assistant#/$defs/ModelRequestBasis',dict(contextEpoch=0,messages=[],basisRefs=[base['basisRef']],skillEvidenceIds=[],toolCatalogVersion=registry.binding()['version'],toolProjections=proof))
    # A stale read never drives a schema for a different current target state.
    ok(h,'generation_save',dict(nodeId=nid,basisRef=base['basisRef'],parameters=dict(ratio='16:9',duration=15,resolution='2K')))
    _,proof=h['bridge'].generation.request_descriptors(pid,h['run']['runId'],original['tools']);assert not proof


def test_real_agent_loop_posts_typed_schema_and_records_the_basis(runtime):
    import importlib.util
    import json
    import pytest
    if importlib.util.find_spec('openjiuwen') is None:pytest.skip('requires pinned Agent environment')
    from uuid import uuid4
    from .test_agent_loop import script,call,frames,wait,records
    r=runtime;configure(r);enable_admission(r);pid,nid=new_node(r)
    h=dict(r=r,pid=pid,session=r.assistant.create_session(pid))
    def respond(body,n):
        if n==1:return call('generation_get',dict(nodeId=nid))
        result=json.loads(body['messages'][-1]['content'])
        if n==2:
            tool=next(t['function'] for t in body['tools'] if t['function']['name']=='generation_save')
            assert tool['parameters']['properties']['parameters']['properties']['duration']['type']=='integer'
            return call('generation_save',dict(nodeId=nid,basisRef=result['basisRef'],parameters=dict(ratio='16:9',duration=15,resolution='2K')))
        assert result['status']=='succeeded',result
        return frames({'content':'配置已保存，没有提交生成。'})
    requests=script(h,respond)
    request=dict(contractVersion=1,modelId=None,mode='write',input=dict(contractVersion=1,projectId=pid,sessionId=h['session']['sessionId'],requestId=str(uuid4()),text='修改指定动效配置，不生成',references=[],previousRunId=None))
    try:
        run=r.agent_engine.submit(request)['run']
        finished=wait(h,run)
        assert finished['status']=='succeeded',finished
        steps=records(h,run,'model_step');assert steps[1]['request']['toolProjections']
        assert query(r,pid,'generation.get',nodeId=nid)['spec']['parameters']['duration']==15
        assert len(requests)==3 and not r.projects.read(pid)['jobs']
    finally:r.agent_engine.close()


def test_assistant_waits_for_actual_motion_publication_once(runtime):
    import json
    from .test_motion_generation_publication import prepare
    from .test_models import sse
    from tests.support.motion_samples import sample as generated_sample
    from .test_agent_tools import records
    r=runtime;requests=[]
    pid,nid,_,_=prepare(r,lambda req:(requests.append(req) or sse(json.dumps(author(generated_sample('brand'))))))
    h=agent(r,pid);r.jobs.start()
    pre=ok(h,'creation_preflight',dict(nodeId=nid))
    out=ok(h,'creation_submit',dict(nodeId=nid,basisRef=pre['basisRef']))
    assert out['data']['waitResult']['outcome']=='completed',out
    assert out['location']['resultVersionId'] and len(requests)==1
    assert len(r.projects.read(pid)['jobs'])==1 and len(records(h,'job_wait'))==1
    assert not records(h,'job_link')[0]['waiting']


def test_sdk_host_wait_outlives_default_tool_timeout_without_repeated_generation(runtime,monkeypatch):
    import json
    from time import sleep
    from .test_motion_generation_publication import prepare
    from .test_models import sse
    from .test_agent_loop import call,frames,wait,request
    from tests.support.motion_samples import sample as generated_sample
    from opendirector_backend.modules.assistant import sdk
    sdk.load()
    import openjiuwen.core.single_agent.ability_manager as abilities
    monkeypatch.setattr(abilities,'DEFAULT_TOOL_CALL_TIMEOUT',.15)
    r=runtime;generated=[]
    pid,nid,_,_=prepare(r,lambda _:sse(json.dumps(author(generated_sample('brand')))))
    h=dict(r=r,pid=pid,session=r.assistant.create_session(pid));steps=[]
    def respond(req):
        body=json.loads(req.content)
        if not body.get('tools'):
            generated.append(body);sleep(.4);return sse(json.dumps(author(generated_sample('brand'))))
        steps.append(body)
        if len(steps)==1:return call('creation_preflight',dict(nodeId=nid))
        out=json.loads(body['messages'][-1]['content'])
        if len(steps)==2:return call('creation_submit',dict(nodeId=nid,basisRef=out['basisRef']))
        assert out['status']=='succeeded' and out['data']['waitResult']['outcome']=='completed',out
        return frames({'content':'动效正式生成完成。'})
    import httpx
    r.models.adapter.transport=httpx.MockTransport(respond);r.jobs.start()
    try:
        run=r.agent_engine.submit(request(h,'生成已有动效并等待'))['run'];result=wait(h,run,timeout=25)
        assert result['status']=='succeeded',result
        assert len(generated)==1 and len(r.projects.read(pid)['jobs'])==1
    finally:r.agent_engine.close()


def test_assistant_continuation_freezes_the_published_work_edits(runtime):
    r=runtime;configure(r);enable_admission(r);pid,nid=new_node(r)
    first=edit(r,pid,nid,dict(key='save',bundle=sample()))['location']['resultVersionId'];h=agent(r,pid)
    base=ok(h,'motion_get',dict(nodeId=nid,scope='working'))
    ok(h,'motion_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='transform',layerId='card',pose=dict(x=77,y=20,scale=1,rotation=0))))
    base=ok(h,'motion_get',dict(nodeId=nid,scope='working'));published=ok(h,'motion_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='publish')))
    config=ok(h,'generation_get',dict(nodeId=nid));ok(h,'generation_save',dict(nodeId=nid,basisRef=config['basisRef'],promptParts=[dict(type='text',text='保留已有调整，优化入场动画')]))
    pre=ok(h,'creation_preflight',dict(nodeId=nid));ok(h,'creation_submit',dict(nodeId=nid,basisRef=pre['basisRef'],wait=False))
    state=r.projects.read(pid);frozen=state['inputSnapshots'][0]['configuration']['motionGeneration']['base']
    assert frozen['resultVersionId']==published['data']['resultVersionId'] and frozen['resultVersionId']!=first
    assert len(state['jobs'])==1 and len([n for n in state['nodes'] if n['kind']=='motion'])==1
    assert query(r,pid,'motion.get',nodeId=nid)['bundle']['scene']['layers'][0]['pose']['x']==77
