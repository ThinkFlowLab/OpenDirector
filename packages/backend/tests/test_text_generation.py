"""Real production text executor with isolated provider HTTP responses."""
import asyncio
from copy import deepcopy
from io import BytesIO
import json
import subprocess
import wave
from threading import Event
from uuid import uuid4

import httpx
import pytest

from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.models.media_inputs import model_inputs,validate_content
from opendirector_backend.kernel.commands import Rejection
from .test_models import sse
from .test_node_content import request,version,text_request,png
from .test_references import create,query,add
from .test_generation_access import submission,wait


@pytest.fixture
def runtime():
    r=create_runtime()
    yield r
    r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()


def configure(r,provider='deepseek',name='deepseek-flash'):
    result=asyncio.run(r.models.action({'contractVersion':1,'action':'save','operationId':str(uuid4()),
        'expectedRevision':r.models.listing()['revision'],'config':{'kind':'text','id':None,'providerId':provider,
        'modelName':name,'keyAction':'replace','apiKey':'private-generation-test-key'},'testToken':None}))
    return result['catalog']['models'][-1]


def setup(r,provider='deepseek',name='deepseek-flash',parts=None):
    model=configure(r,provider,name);pid=r.projects.create('文本生成隔离验收')['id'];node=create(r,pid)
    save(r,pid,node,model,parts if parts is not None else [{'type':'text','text':'只生成新的正文'}])
    return pid,node,model


def save(r,pid,node,model,parts):
    base=query(r,pid,'generation.get',{'nodeId':node['id']})
    value={'nodeId':node['id'],'specId':base['spec']['id'] if base['spec'] else None,'promptParts':parts,
        'modelBinding':{'modelConfigId':model['id'],'modelId':model['modelName'],'capabilityKey':'openai.text.'+model['providerId']},
        'parameters':{},'parameterSchemaKey':None}
    result=r.commands.submit(request(pid,'generation.save',value,base['expectedVersions']))
    assert result['outcome']=='applied',result


def launch(r,pid,node):
    r.jobs.start();command=submission(r,pid,node['id']);receipt=r.commands.submit(command)
    assert receipt['outcome']=='accepted',receipt
    detail=wait(r,pid,receipt['jobIds'][0],lambda v:v['task']['job']['status'] in {'succeeded','failed'} or v['task']['job']['status']=='interrupted' and v['task']['job']['phase']!='awaiting_registration')
    return detail,command,receipt


def imported(r,pid,kind,raw,name):
    node=create(r,pid,kind);upload=r.assets.upload(pid,kind,BytesIO(raw))
    result=r.commands.submit(request(pid,'node.import_file',{'nodeId':node['id'],'importToken':upload['importToken'],
        'name':name,'incomingPolicy':'reject','impactFingerprint':None},[version(node)]))
    assert result['outcome']=='applied',result
    return node


def test_text_reference_body_tokens_freeze_output_adoption_and_reopen(runtime):
    r=runtime;seen=[];pid,node,model=setup(r)
    source=create(r,pid);assert r.commands.submit(text_request(pid,source,'明确引用的文字'))['outcome']=='applied'
    other=create(r,pid);r.commands.submit(text_request(pid,other,'未引用的正文不能提交'))
    r.commands.submit(text_request(pid,next(n for n in r.projects.read(pid)['nodes'] if n['id']==node['id']),'目标旧正文不能隐式提交'))
    add(r,pid,source['id'],node['id']);ref=r.projects.read(pid)['references'][0]
    save(r,pid,node,model,[{'type':'text','text':'根据'}, {'type':'reference','referenceId':ref['id']},{'type':'text','text':'生成'}])
    def handler(req):
        seen.append(json.loads(req.content));return sse('真实协议生成的正文')
    r.models.adapter.transport=httpx.MockTransport(handler)
    final,command,receipt=launch(r,pid,node)
    assert final['task']['job']['status']=='succeeded' and final['adoptions'][0]['outcome']=='adopted'
    payload=seen[0];assert len(payload['messages'])==1
    encoded=json.dumps(payload,ensure_ascii=False)
    assert '明确引用的文字' in encoded and '根据【参考1：' in encoded
    assert '未引用的正文不能提交' not in encoded and '目标旧正文不能隐式提交' not in encoded and 'thinking' not in encoded
    asset=final['task']['job']['outputs'][0]['asset']['assetId'];body=r.assets.open_content(pid,asset)
    try:assert body.handle.read().decode()=='真实协议生成的正文'
    finally:body.close()
    assert final['inputSnapshot']['configuration']['model']['inputKinds']==['text','image']
    r.projects.close_all();assert r.commands.submit(command)==receipt and len(seen)==1
    assert query(r,pid,'job.get',{'jobId':receipt['jobIds'][0]})['task']['job']['status']=='succeeded'
    assert 'private-generation-test-key' not in json.dumps(r.projects.read(pid))


@pytest.mark.parametrize('provider,name',[('deepseek','deepseek-flash'),
    ('minimax','MiniMax-M4'),('minimax','MiniMax-M3.1-Flash'),('minimax','unknown-alias')])
def test_real_image_bytes_are_submitted_even_without_prompt_token(runtime,provider,name):
    r=runtime;pid,node,_=setup(r,provider,name);image=imported(r,pid,'image',png(),'input.png');add(r,pid,image['id'],node['id'])
    seen=[]
    def handler(req):seen.append(json.loads(req.content));return sse('看到了图片')
    r.models.adapter.transport=httpx.MockTransport(handler)
    final,_,_=launch(r,pid,node)
    assert final['task']['job']['status']=='succeeded'
    blocks=seen[0]['messages'][0]['content'];assert any(b['type']=='image_url' and b['image_url']['url'].startswith('data:image/png;base64,') for b in blocks)
    assert final['inputSnapshot']['configuration']['model']['inputKinds']==(None if name=='unknown-alias' else ['text','image'] if provider=='deepseek' else ['text','image','video'])


@pytest.mark.parametrize('name',['MiniMax-M4','MiniMax-M3.1-Flash'])
def test_minimax_video_reference_sends_video_bytes(runtime,tmp_path,name):
    path=tmp_path/'video.mp4';subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=16x16:r=1:d=1',
        '-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(path)],check=True,capture_output=True,timeout=15)
    r=runtime;pid,node,_=setup(r,'minimax',name)
    video=imported(r,pid,'video',path.read_bytes(),'reference.mp4');add(r,pid,video['id'],node['id']);seen=[]
    def handler(req):seen.append(json.loads(req.content));return sse('视频摘要')
    r.models.adapter.transport=httpx.MockTransport(handler);final,_,_=launch(r,pid,node)
    assert final['task']['job']['status']=='succeeded'
    assert any(b['type']=='video_url' and b['video_url']['url'].startswith('data:video/mp4;base64,') for b in seen[0]['messages'][0]['content'])


def test_known_unsupported_image_can_be_added_but_is_rejected_before_admission(runtime):
    r=runtime;pid,node,_=setup(r,name='deepseek-v4-pro');image=imported(r,pid,'image',png(),'input.png')
    add(r,pid,image['id'],node['id']);before=deepcopy(r.projects.read(pid))
    result=r.commands.submit(submission(r,pid,node['id']))
    assert result['error']['code']=='MODEL_INPUT_NOT_SUPPORTED' and not r.projects.read(pid)['jobs']
    assert r.projects.read(pid)['references']==before['references']
    assert query(r,pid,'reference.candidates',{'anchorNodeId':node['id'],'direction':'upstream'})['typeCandidates']


def test_discovery_modalities_are_connection_scoped_and_missing_is_unknown(runtime):
    r=runtime;model=configure(r,name='alias')
    config={'kind':'text','id':model['id'],'providerId':'deepseek','modelName':'alias','keyAction':'keep','apiKey':''}
    for kinds in [['text'],None,['text','image']]:
        row={'id':'alias'}
        if kinds is not None:row['input_modalities']=kinds
        r.models.adapter.transport=httpx.MockTransport(lambda req:httpx.Response(200,json={'data':[row]}))
        value=asyncio.run(r.models.action({'contractVersion':1,'action':'discover','config':config}))
        assert value['models']==[{'id':'alias','name':'alias'}]
        state=r.models.generation_state()['models'][0];assert model_inputs(state)==kinds
    config.update(keyAction='replace',apiKey='changed-key')
    asyncio.run(r.models.action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':r.models.listing()['revision'],'config':config,'testToken':None}))
    assert r.models.generation_state()['models'][0]['discoveredInputKinds'] is None


@pytest.mark.parametrize('response,status,code',[
    (lambda:sse('partial','length'),'failed','MODEL_OUTPUT_INCOMPLETE'),
    (lambda:sse('','stop'),'failed','MODEL_OUTPUT_EMPTY'),
    (lambda:httpx.Response(400,json={'error':{'message':'Unsupported image private-generation-test-key'}}),'failed','REMOTE_SUBMISSION_REJECTED'),
    (lambda:httpx.Response(200,json={'base_resp':{'status_code':2013,'status_msg':'Invalid input'}}),'failed','REMOTE_SUBMISSION_REJECTED'),
    (lambda:httpx.Response(503,json={'error':{'message':'upstream unavailable'}}),'interrupted','MODEL_REMOTE_ERROR'),
    (lambda:httpx.Response(200,headers={'content-type':'text/event-stream'},content='data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'),'interrupted','MODEL_STREAM_INTERRUPTED'),
    (lambda:httpx.Response(200,headers={'content-type':'text/event-stream'},content='data: {"error":{"message":"Unsupported input"}}\n\n'),'failed','MODEL_REMOTE_ERROR')])
def test_failures_do_not_publish_partial_outputs_or_overwrite_body(runtime,response,status,code):
    r=runtime;pid,node,_=setup(r);r.commands.submit(text_request(pid,node,'原正文'))
    before=deepcopy(r.projects.read(pid));r.models.adapter.transport=httpx.MockTransport(lambda req:response())
    final,command,receipt=launch(r,pid,node);job=final['task']['job']
    assert job['status']==status and job['error']['code']==code,job
    assert not job['outputs'] and not final['adoptions']
    state=r.projects.read(pid);assert state['assets']==before['assets'] and state['resultVersions']==before['resultVersions']
    assert 'private-generation-test-key' not in json.dumps(job['error'])
    assert r.commands.submit(command)==receipt


def test_edit_during_stream_preserves_user_selection_and_keeps_candidate(runtime):
    r=runtime;pid,node,_=setup(r);entered=Event();release=Event()
    def handler(req):entered.set();assert release.wait(8);return sse('新生成候选')
    r.models.adapter.transport=httpx.MockTransport(handler);r.jobs.start()
    result=r.commands.submit(submission(r,pid,node['id']));assert entered.wait(5)
    current=next(n for n in r.projects.read(pid)['nodes'] if n['id']==node['id'])
    assert r.commands.submit(text_request(pid,current,'用户较新的正文'))['outcome']=='applied'
    release.set();final=wait(r,pid,result['jobIds'][0],lambda v:v['task']['job']['status']=='succeeded')
    assert final['adoptions'][0]['outcome']!='adopted'


def test_empty_input_rejected_without_job_and_content_limits_are_explicit(runtime):
    r=runtime;pid,node,_=setup(r,parts=[])
    assert r.commands.submit(submission(r,pid,node['id']))['error']['code']=='INPUT_NOT_READY'
    assert not r.projects.read(pid)['jobs']
    config={'providerId':'minimax'}
    row={'asset':{'kind':'image'},'metadata':{'mimeType':'image/png','sizeBytes':11*1024**2},'sourceTrace':{'title':'大图'}}
    with pytest.raises(Rejection,match='MODEL_INPUT_TOO_LARGE'):validate_content(config,[row])
    row.update(asset={'kind':'video'},metadata={'mimeType':'video/webm','sizeBytes':100})
    with pytest.raises(Rejection,match='MODEL_INPUT_FORMAT_UNSUPPORTED'):validate_content(config,[row])


def test_audio_reference_is_preserved_and_explicitly_rejected_until_adapter_exists(runtime):
    r=runtime;pid,node,_=setup(r);data=BytesIO()
    with wave.open(data,'wb') as audio:
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(8000);audio.writeframes(b'\0\0'*8000)
    source=imported(r,pid,'audio',data.getvalue(),'reference.wav');add(r,pid,source['id'],node['id'])
    receipt=r.commands.submit(submission(r,pid,node['id']))
    assert receipt['error']['code']=='MODEL_INPUT_NOT_SUPPORTED' and '当前接入暂不支持' in receipt['error']['message']
    assert not r.projects.read(pid)['jobs'] and len(r.projects.read(pid)['references'])==1
