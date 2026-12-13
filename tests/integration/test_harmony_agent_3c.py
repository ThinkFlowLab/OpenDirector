"""Real Harmony Agent composition and SDK; provider traffic is explicitly controlled."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
from threading import Event
import time
from uuid import uuid4
import httpx
import pytest
from fastapi.testclient import TestClient
from opendirector_contracts import ContractError
from opendirector_local.harmony import create_host_runtime
from opendirector_local.host_transport import create_host_app
from opendirector_local.lifecycle import HostLifecycle
from packages.backend.tests.test_agent_loop import frames,call

ROOT=Path(__file__).resolve().parents[2]
PAGE=ROOT/'tests/fixtures/harmony/stage/python/project-page'


def uid():return str(uuid4())


def action(r,action,**values):return asyncio.run(r.text_agent.model_action(dict(contractVersion=1,action=action,**values)))


def model(r,provider='deepseek',**changes):
    config=dict(kind='text',id=None,providerId=provider,modelName='deepseek-flash' if provider=='deepseek' else 'MiniMax-M3.1-Flash',keyAction='replace',apiKey='3c-fixture-secret')
    config.update(changes)
    out=action(r,'save',operationId=uid(),expectedRevision=r.models.listing()['revision'],config=config,testToken=None)
    return next(m for m in out['catalog']['models'] if m['providerId']==provider and m['modelName']==config['modelName'])


@pytest.fixture
def r(tmp_path):
    files=tmp_path/'files';cache=tmp_path/'cache';files.mkdir();cache.mkdir()
    runtime=create_host_runtime(files,cache,validation_faults=True,model_transport=httpx.MockTransport(lambda req:frames({'content':'讨论回复。'})))
    try:yield runtime
    finally:runtime.agent_engine.close();runtime.jobs.stop();runtime.assistant.interrupt_active();runtime.projects.close_all();runtime.processes.shutdown()


def session(r):
    pid=r.projects.create('3C isolated live-loop validation')['id']
    s=r.text_agent.session(dict(contractVersion=1,projectId=pid,title='3C actual Agent controlled-network test'))['session']
    return pid,s


def request(pid,sid,text='只讨论创意，暂不保存。',mid=None,previous=None):
    return dict(contractVersion=1,input=dict(contractVersion=1,projectId=pid,sessionId=sid,requestId=uid(),text=text,references=[],previousRunId=previous),modelId=mid,mode='write')


def wait(r,pid,rid):
    deadline=time.monotonic()+30
    while time.monotonic()<deadline:
        out=r.assistant.query(dict(contractVersion=1,projectId=pid,query='agent.run.get',payload=dict(runId=rid)))['run']
        if out['finishedAt'] or out['status']=='interrupted':return out
        time.sleep(.02)
    raise AssertionError(('run did not settle',out))


def script(r,callback):
    calls=[]
    def respond(req):
        body=json.loads(req.content);calls.append((str(req.url),body))
        return callback(body,len(calls))
    r.models.adapter.transport=httpx.MockTransport(respond)
    return calls


def test_two_text_providers_config_receipts_and_secret_boundaries(r):
    pid,s=session(r);a=model(r);b=model(r,'minimax')
    listing=r.models.listing()
    assert [p['kinds'] for p in listing['providers']]==[['text'],['text']]
    assert {p['id'] for p in listing['providers']}=={'deepseek','minimax'}
    assert '3c-fixture-secret' not in json.dumps(listing)
    for p in ['deepseek','minimax']:
        with pytest.raises(ContractError,match='CAPABILITY_UNAVAILABLE'):model(r,p,kind='image')
    assert r.agent_engine.thread is None
    value=request(pid,s['sessionId']);value['input']['references']=[dict(nodeId=uid(),resultVersionId=None)]
    with pytest.raises(ContractError,match='NOT_FOUND'):r.text_agent.prepare(value)
    assert not r.text_agent.inputs.path.exists()


@pytest.mark.parametrize('provider',['deepseek','minimax'])
def test_real_sdk_multiturn_create_edit_receipts_and_artifact_pagination(r,provider):
    m=model(r,provider);pid,s=session(r);sid=s['sessionId']
    talk=script(r,lambda *_:frames({'content':'先讨论雨夜小猫，不写节点。'}))
    first=request(pid,sid,mid=m['id']);out=r.text_agent.submit(first);run=wait(r,pid,out['run']['runId'])
    assert run['status']=='succeeded' and len(talk)==1 and not r.projects.read(pid)['nodes']
    def write(body,n):
        if n==1:return call('node_create',dict(kind='text',title='3C 雨夜剧本'))
        result=json.loads(body['messages'][-1]['content'])
        if n==2:return call('text_save',dict(nodeId=result['location']['nodeId'],basisRef=result['basisRef'],text='第一版剧本。'+('正文'*2500)))
        return frames({'content':'第一版已保存。'})
    writes=script(r,write);value=request(pid,sid,'请写剧本并保存。',m['id'],run['runId'])
    prepared=r.text_agent.prepare(value);accepted=r.text_agent.submit(value);run=wait(r,pid,accepted['run']['runId'])
    assert run['status']=='succeeded' and len(writes)==3,(run,writes)
    assert ('max_tokens' if provider=='deepseek' else 'max_completion_tokens') in writes[0][1]
    assert all(len(body['tools'])==14 for _,body in writes)
    snapshot=r.projects.read(pid);assert len(snapshot['nodes'])==len(snapshot['resultVersions'])==1
    nid=snapshot['nodes'][0]['id'];old=snapshot['resultVersions'][0]['id']
    first_artifacts=r.text_agent.artifacts(pid,run['runId'])['items'];saved=next(v for v in first_artifacts if v['resultVersionId'])
    assert saved['content']['nextOffset']==4096
    tail=r.text_agent.artifact(pid,run['runId'],saved['operationId'],4096)['item']
    assert saved['content']['text']+tail['content']['text']=='第一版剧本。'+('正文'*2500)
    def edit(body,n):
        if n==1:return call('node_read',dict(nodeId=nid))
        if n==2:
            result=json.loads(body['messages'][-1]['content'])
            return call('text_save',dict(nodeId=nid,basisRef=result['basisRef'],text='第二版：结尾温暖，小猫找到了家。'))
        return frames({'content':'原节点已更新，旧版保留。'})
    edits=script(r,edit);next_input=request(pid,sid,'保留人物，把原剧本结尾改得温暖。',m['id'],run['runId'])
    second=r.text_agent.submit(next_input)['run'];second=wait(r,pid,second['runId'])
    assert second['status']=='succeeded' and len(edits)==3
    state=r.projects.read(pid);assert len(state['nodes'])==1 and len(state['resultVersions'])==2 and not state['jobs']
    assert r.text_agent.artifact(pid,run['runId'],saved['operationId'])['item']['resultVersionId']==old
    before=deepcopy(state);again=r.text_agent.submit(value)
    assert again['run']['runId']==run['runId'] and r.projects.read(pid)==before and len(edits)==3
    events=r.assistant.query(dict(contractVersion=1,projectId=pid,query='agent.run.events',payload=dict(runId=second['runId'],after=0,limit=100)))['events']
    assert any(e['type']=='model.partial' for e in events) and any(e['type']=='tool.finished' for e in events)
    assert r.agent_tools.web is None and r.agent_tools.generation is None
    assert prepared['input']['modelBinding']['providerId']==provider


def test_retained_default_model_cannot_silently_switch_or_change_revision(r):
    a=model(r);b=model(r,'minimax');pid,s=session(r);value=request(pid,s['sessionId'])
    prepared=r.text_agent.prepare(value)
    action(r,'default',operationId=uid(),expectedRevision=r.models.listing()['revision'],id=b['id'])
    calls=script(r,lambda *_:frames({'content':'按原选择回答。'}))
    run=r.text_agent.submit(value)['run'];assert wait(r,pid,run['runId'])['status']=='succeeded'
    assert calls[0][0].startswith('https://api.deepseek.com')
    next_input=request(pid,s['sessionId'],mid=a['id']);r.text_agent.prepare(next_input)
    model(r,id=a['id'],modelName='changed')
    with pytest.raises(ContractError,match='MODEL_CONFIGURATION_CHANGED'):r.text_agent.submit(next_input)
    assert len(calls)==1 and r.text_agent.lookup(pid,next_input['input']['requestId'])['run'] is None
    r.text_agent.discard(pid,next_input['input']['requestId'])
    with pytest.raises(ContractError,match='AGENT_INPUT_CANCELLED'):r.text_agent.submit(next_input)


def test_acceptance_response_loss_queries_original_run_never_repeats_model(r,monkeypatch):
    model(r);pid,s=session(r);value=request(pid,s['sessionId']);calls=script(r,lambda *_:frames({'content':'唯一回复。'}))
    submit=r.agent_engine.submit
    def dropped(*a,**kw):submit(*a,**kw);raise OSError('controlled loss after acceptance')
    monkeypatch.setattr(r.agent_engine,'submit',dropped)
    with pytest.raises(ContractError,match='AGENT_SUBMIT_UNKNOWN'):r.text_agent.submit(value)
    found=r.text_agent.lookup(pid,value['input']['requestId']);run=wait(r,pid,found['run']['runId']);assert run['status']=='succeeded'
    monkeypatch.setattr(r.agent_engine,'submit',submit)
    assert r.text_agent.submit(value)['run']['runId']==run['runId'] and len(calls)==1
    different=deepcopy(value);different['input']['text']='changed intent'
    with pytest.raises(ContractError,match='AGENT_REQUEST_ID_REUSED'):r.text_agent.prepare(different)


@pytest.mark.parametrize('variant',['auth','rate','incomplete'])
def test_provider_errors_keep_input_and_do_not_retry_or_write(r,variant):
    model(r);pid,s=session(r)
    def respond(*_):
        if variant=='auth':return httpx.Response(401,json={'error':{'message':'invalid 3c-fixture-secret'}})
        if variant=='rate':return httpx.Response(429,json={'error':{'message':'rate limited'}})
        return httpx.Response(200,headers={'Content-Type':'text/event-stream'},content='data: '+json.dumps({'choices':[{'delta':{'tool_calls':[{'index':0,'id':'x','function':{'name':'node_create','arguments':'{"kind":'}}]}}]})+'\n\n')
    calls=script(r,respond);value=request(pid,s['sessionId']);run=r.text_agent.submit(value)['run'];run=wait(r,pid,run['runId'])
    assert run['status']=='failed' and len(calls)==1 and not r.projects.read(pid)['nodes']
    assert '3c-fixture-secret' not in json.dumps(run)
    assert r.text_agent.lookup(pid,value['input']['requestId'])['run']['runId']==run['runId']


def test_stop_during_stream_keeps_partial_and_gates_later_tools(r):
    model(r);pid,s=session(r);started=Event()
    class Waiting(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield ('data: '+json.dumps({'choices':[{'delta':{'content':'保留部分回复。'}}]})+'\n\n').encode()
            started.set()
            while True:await asyncio.sleep(.03)
    calls=[]
    def respond(req):calls.append(req);return httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Waiting())
    r.models.adapter.transport=httpx.MockTransport(respond)
    run=r.text_agent.submit(request(pid,s['sessionId']))['run'];assert started.wait(15)
    r.agent_engine.stop(dict(contractVersion=1,projectId=pid,runId=run['runId']))
    out=wait(r,pid,run['runId']);assert out['status']=='stopped' and len(calls)==1
    assert not r.projects.read(pid)['nodes']


def test_sdk_failure_never_leaves_queued_run_and_request_can_be_fenced(r,monkeypatch):
    model(r);pid,s=session(r)
    from opendirector_backend.modules.assistant import sdk
    def failure():raise ContractError('AGENT_ENGINE_UNAVAILABLE','controlled SDK failure')
    monkeypatch.setattr(sdk,'load',failure);value=request(pid,s['sessionId'])
    with pytest.raises(ContractError,match='AGENT_ENGINE_UNAVAILABLE'):r.text_agent.submit(value)
    row=r.text_agent.lookup(pid,value['input']['requestId']);assert row['run'] is None and not row['processing']
    assert r.text_agent.discard(pid,value['input']['requestId'])['state']=='cancelled'


def test_http_routes_auth_scope_drafts_and_unsupported_inputs(r):
    host=HostLifecycle(r,url='http://127.0.0.1')
    with TestClient(create_host_app(r,PAGE,controller=host,restore=False),base_url='http://127.0.0.1',headers={'Authorization':'Bearer '+host.auth.token}) as client:
        listing=client.get('/api/v1/models');assert listing.status_code==200 and len(listing.json()['providers'])==2
        m=model(r);pid,s=session(r);sid=s['sessionId']
        draft=dict(parts=[dict(type='text',text='未发送草稿')],modelId=m['id'],mode='write')
        saved=client.post('/api/v1/agent/draft',json=dict(contractVersion=1,projectId=pid,sessionId=sid,expectedRevision=s['revision'],draft=draft));assert saved.status_code==200,saved.text
        assert client.post('/api/v1/agent/draft',json=dict(contractVersion=1,projectId=pid,sessionId=sid,expectedRevision=s['revision'],draft=draft)).status_code==409
        value=request(pid,sid);prepared=client.post('/api/v1/agent/inputs/prepare',json=value);assert prepared.status_code==200,prepared.text
        pid2=r.projects.create('other')['id']
        assert client.get('/api/v1/agent/inputs/'+value['input']['requestId'],params={'projectId':pid2}).status_code==404
        value['input']['references']=[dict(nodeId=uid(),resultVersionId=None)]
        assert client.post('/api/v1/agent/submit',json=value).status_code==409
        for path in ['/api/v1/chat','/api/v1/agent/execute']:
            assert client.post(path,json={}).status_code==501
        assert client.get('/project-check/text-agent.js').status_code==200
        assert client.get('/api/v1/models',headers={'Authorization':'Bearer invalid'}).status_code==401


def test_original_admission_and_terminal_session_survive_runtime_reopen(r):
    model(r);pid,s=session(r);value=request(pid,s['sessionId']);out=r.text_agent.submit(value);run=wait(r,pid,out['run']['runId'])
    before=r.text_agent.lookup(pid,value['input']['requestId']);r.agent_engine.close();r.projects.close_all()
    reopened=create_host_runtime(r.paths.files,r.paths.cache,model_transport=httpx.MockTransport(lambda _:pytest.fail('reopen must not request a model')))
    try:
        reopened.assistant.interrupt_active()
        assert reopened.text_agent.lookup(pid,value['input']['requestId'])==before
        assert reopened.agent_engine.thread is None
        assert reopened.text_agent.submit(value)['run']['runId']==run['runId']
        assert reopened.agent_engine.thread is None
    finally:reopened.agent_engine.close();reopened.projects.close_all();reopened.processes.shutdown()


def test_unavailable_tools_are_rejected_before_any_effect(r):
    model(r);pid,s=session(r);calls=script(r,lambda *_:call('web_search',dict(query='uninstalled capability')))
    run=r.text_agent.submit(request(pid,s['sessionId']))['run'];out=wait(r,pid,run['runId'])
    assert out['status']=='failed' and len(calls)==1 and not r.projects.read(pid)['nodes']
    assert r.agent_tools.web is None


def test_real_adapter_rejects_self_signed_https_and_does_not_send_credentials(r):
    from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
    from threading import Thread
    import ssl
    from opendirector_backend.modules.models.provider import Provider,ProviderRegistry
    seen=[]
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path);self.send_response(200);self.end_headers();self.wfile.write(b'{"data":[]}')
        def log_message(self,*a):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(ROOT/'tests/fixtures/harmony/stage/python/untrusted-cert.pem',ROOT/'tests/fixtures/harmony/stage/python/untrusted-key.pem')
    server.socket=context.wrap_socket(server.socket,server_side=True)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        profiles=ProviderRegistry([Provider('deepseek','controlled TLS endpoint','https://127.0.0.1:'+str(server.server_port))])
        r.models.registry=profiles;r.models.adapter.registry=profiles;r.models.adapter.transport=None
        m=model(r)
        with pytest.raises(ContractError,match='MODEL_CONNECTION_FAILED'):asyncio.run(r.models.adapter.discover(r.models.config(m['id'])))
        assert not seen
    finally:server.shutdown();server.server_close();thread.join(timeout=3)


def test_running_shutdown_reopens_as_interrupted_without_network_resume(r):
    model(r);pid,s=session(r);begun=Event()
    class Waiting(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield ('data: '+json.dumps({'choices':[{'delta':{'content':'已收到的部分。'}}]})+'\n\n').encode();begun.set()
            while True:await asyncio.sleep(.02)
    r.models.adapter.transport=httpx.MockTransport(lambda _:httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Waiting()))
    value=request(pid,s['sessionId']);run=r.text_agent.submit(value)['run'];assert begun.wait(15)
    r.agent_engine.close();r.assistant.interrupt_active();r.projects.close_all()
    reopened=create_host_runtime(r.paths.files,r.paths.cache,model_transport=httpx.MockTransport(lambda _:pytest.fail('shutdown recovery must not call model')))
    try:
        reopened.assistant.interrupt_active();row=reopened.text_agent.lookup(pid,value['input']['requestId'])
        assert row['run']['status']=='interrupted' and reopened.agent_engine.thread is None
        assert reopened.text_agent.submit(value)['run']['runId']==run['runId'] and reopened.agent_engine.thread is None
        out=reopened.agent_engine.stop(dict(contractVersion=1,projectId=pid,runId=run['runId']))['run']
        assert out['status']=='stopped' and reopened.agent_engine.thread is None
    finally:reopened.agent_engine.close();reopened.projects.close_all();reopened.processes.shutdown()


@pytest.mark.parametrize('field',['request','modelBinding'])
def test_corrupted_original_input_or_binding_is_never_dispatched(r,field):
    model(r);pid,s=session(r);value=request(pid,s['sessionId']);original=r.text_agent.prepare(value)
    with r.text_agent.inputs.transaction(write=True) as db:
        row=r.text_agent.inputs.get(db,value['input']['requestId'])
        if field=='request':row['request']['input']['text']='corrupted text'
        else:row['modelBinding']['modelRevision']+=1
        r.text_agent.inputs.save(db,row)
    calls=script(r,lambda *_:pytest.fail('must reject corruption before model I/O'))
    with pytest.raises(ContractError,match='AGENT_RECORD_MISMATCH'):r.text_agent.submit(value)
    assert not calls and not r.projects.read(pid)['nodes']
