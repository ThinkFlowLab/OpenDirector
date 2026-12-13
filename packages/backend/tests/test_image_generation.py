"""Production image adapter with controlled HTTP, real files and durable task recovery."""
import asyncio
from copy import deepcopy
import json
from io import BytesIO
import subprocess
import wave
from threading import Event
from uuid import uuid4

import httpx
import pytest
from opendirector_local.bootstrap import create_runtime
from opendirector_contracts import ContractError
from opendirector_backend.modules.models.image_generation import DEFAULTS,SCHEMA_KEY
from opendirector_backend.modules.jobs.executors import ExecutionInterrupted
from .test_text_generation import runtime,launch,imported
from .test_node_content import png,request,version,text_request
from .test_references import create,query,add
from .test_generation_access import submission,wait


def configure(r,name='MiniMax-H3-Image'):
    return asyncio.run(r.models.action({'contractVersion':1,'action':'save','operationId':str(uuid4()),
        'expectedRevision':r.models.listing()['revision'],'config':{'id':None,'kind':'image','providerId':'minimax',
        'modelName':name,'keyAction':'replace','apiKey':'private-image-secret'},'testToken':None}))['catalog']['models'][-1]


def save(r,pid,node,model,parts=None,**parameters):
    base=query(r,pid,'generation.get',{'nodeId':node['id']})
    return r.commands.submit(request(pid,'generation.save',{'nodeId':node['id'],'specId':base['spec']['id'] if base['spec'] else None,
        'promptParts':parts if parts is not None else [{'type':'text','text':'生成一只橘猫'}],
        'modelBinding':{'modelConfigId':model['id'],'modelId':model['modelName'],'capabilityKey':'minimax.image'},
        'parameterSchemaKey':SCHEMA_KEY,'parameters':{**deepcopy(DEFAULTS),**parameters}},base['expectedVersions']))


def setup(r,name='MiniMax-H3-Image'):
    model=configure(r,name);pid=r.projects.create('图片生成隔离')['id'];node=create(r,pid,'image')
    assert save(r,pid,node,model)['outcome']=='applied';return pid,node,model


def transport(r,posts,gets,*,error=None,download=None):
    def handler(req):
        if req.method=='POST':
            posts.append((str(req.url),json.loads(req.content)))
            assert req.headers['authorization']=='Bearer private-image-secret'
            if error:return error(req)
            return httpx.Response(200,json={'data':[{'url':'https://images.example/output.png?signature=signed-private-value','revised_prompt':'增强后的文字'}],'output_format':'png'})
        gets.append(req)
        assert 'authorization' not in req.headers
        return download(req) if download else httpx.Response(200,content=png(128,128))
    r.models.adapter.transport=httpx.MockTransport(handler)


@pytest.mark.parametrize('name',['MiniMax-H3-Image','MiniMax-H3-Image-Highspeed','manual-image-alias'])
def test_text_to_image_request_formal_output_adoption_download_and_replay(runtime,name):
    r=runtime;pid,node,model=setup(r,name);posts=[];gets=[];transport(r,posts,gets)
    final,command,receipt=launch(r,pid,node)
    assert final['task']['job']['status']=='succeeded',final
    assert final['adoptions'][0]['outcome']=='adopted'
    url,payload=posts[0];assert url=='https://api.minimax.cn/v1/images/generations'
    assert payload=={'model':name,'prompt':'生成一只橘猫','aspect_ratio':'auto','area':'1K','size':'auto','n':1,
        'output_format':'jpeg','output_compression':95,'aigc_watermark':False,'response_format':'url','stream':False,'disable_prompt_enhanced':False}
    frozen=final['inputSnapshot']['configuration']['spec']['parameters'];assert frozen==DEFAULTS
    asset=r.projects.read(pid)['assets'][0];assert asset['metadata']['width']==128 and asset['metadata']['mimeType']=='image/png'
    content=r.assets.open_content(pid,asset['id'])
    try:assert content.handle.read()==png(128,128)
    finally:content.close()
    assert r.commands.submit(command)==receipt and len(posts)==len(gets)==1
    assert 'private-image-secret' not in json.dumps(r.projects.read(pid)) and 'signed-private-value' not in json.dumps(final)
    r.projects.close_all();assert query(r,pid,'job.get',{'jobId':receipt['jobIds'][0]})==final


def test_edit_submits_ordered_actual_images_all_text_references_and_inline_labels(runtime):
    r=runtime;pid,node,model=setup(r);a=imported(r,pid,'image',png(128,128),'a.png');b=imported(r,pid,'image',png(128,256),'b.png')
    text=create(r,pid);r.commands.submit(text_request(pid,text,'参考中的真实正文'))
    ra=add(r,pid,a['id'],node['id']);rt=add(r,pid,text['id'],node['id']);rb=add(r,pid,b['id'],node['id'])
    assert save(r,pid,node,model,[{'type':'text','text':'把'}, {'type':'reference','referenceId':rb['id']},
        {'type':'text','text':'的颜色用于'}, {'type':'reference','referenceId':ra['id']}],mode='image_edit',aspect_ratio='16:9',area='2K')['outcome']=='applied'
    posts=[];gets=[];transport(r,posts,gets);final,_,_=launch(r,pid,node)
    assert final['task']['job']['status']=='succeeded',final
    endpoint,payload=posts[0];assert endpoint.endswith('/images/edits') and 'disable_prompt_enhanced' not in payload
    assert payload['prompt'].startswith('把图2的颜色用于图1') and '参考中的真实正文' in payload['prompt']
    assert len(payload['images'])==2 and payload['images'][0]['image_url']!=payload['images'][1]['image_url']
    assert all(i['image_url'].startswith('data:image/png;base64,') for i in payload['images'])
    assert payload['area']=='2K' and payload['aspect_ratio']=='16:9' and rt['id'] in json.dumps(final['inputSnapshot'])


@pytest.mark.parametrize('parameters',[{'n':2},{'area':'8K'},{'aspect_ratio':'10:1'},{'size':'1024x1024'},{'stream':True},{'output_format':'png'}])
def test_invalid_or_hidden_parameters_are_rejected_by_public_save(runtime,parameters):
    r=runtime;pid,node,model=setup(r);before=r.projects.read(pid)
    receipt=save(r,pid,node,model,**parameters)
    assert receipt['outcome']=='rejected' and receipt['error']['code']=='INVALID_PARAMETERS'
    assert r.projects.read(pid)==before


@pytest.mark.parametrize('mode,reference,code',[('text_to_image',True,'MODEL_INPUT_NOT_SUPPORTED'),
    ('image_edit',False,'INPUT_NOT_READY'),('image_edit','small','MODEL_INPUT_NOT_SUPPORTED')])
def test_mode_reference_mismatch_prevents_admission_without_deleting_input(runtime,mode,reference,code):
    r=runtime;pid,node,model=setup(r)
    if reference:
        source=imported(r,pid,'image',png(16,16) if reference=='small' else png(128,128),'reference.png');add(r,pid,source['id'],node['id'])
    assert save(r,pid,node,model,mode=mode)['outcome']=='applied';before=r.projects.read(pid)
    out=r.commands.submit(submission(r,pid,node['id']))
    assert out['outcome']=='rejected' and out['error']['code']==code
    assert not r.projects.read(pid)['jobs'] and r.projects.read(pid)==before


@pytest.mark.parametrize('kind',['video','audio'])
def test_open_graph_references_reach_image_adapter_preflight_without_admitting_task(runtime,tmp_path,kind):
    r=runtime;pid,node,model=setup(r);posts=[];gets=[];transport(r,posts,gets)
    if kind=='video':
        path=tmp_path/'input.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=16x16:r=1:d=1',
            '-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(path)],check=True,capture_output=True,timeout=15)
        raw=path.read_bytes();name=path.name
    else:
        buf=BytesIO()
        with wave.open(buf,'wb') as out:
            out.setnchannels(1);out.setsampwidth(2);out.setframerate(16000);out.writeframes(b'\0\0'*16000)
        raw=buf.getvalue();name='input.wav'
    source=imported(r,pid,kind,raw,name)
    ref=add(r,pid,source['id'],node['id'])
    parts=[{'type':'text','text':'请参考'}, {'type':'reference','referenceId':ref['id']}]
    assert save(r,pid,node,model,parts)['outcome']=='applied'
    before=r.projects.read(pid)
    preflight=query(r,pid,'creation.preflight',{'nodeId':node['id']})
    assert not preflight['executionAvailable'] and not preflight['inputsReady']
    assert any(i['code']=='MODEL_INPUT_NOT_SUPPORTED' for i in preflight['issues'])
    receipt=r.commands.submit(submission(r,pid,node['id']))
    assert receipt['outcome']=='rejected' and receipt['error']['code']=='MODEL_INPUT_NOT_SUPPORTED'
    assert '请重新调整参考内容' in receipt['error']['message']
    assert r.projects.read(pid)==before and not before['jobs'] and not before['inputSnapshots']
    assert not posts and not gets
    r.projects.close_all()
    assert r.projects.read(pid)==before


def test_upload_with_cross_kind_inputs_checks_impact_and_preserves_outgoing_and_configuration(runtime):
    from .test_references import add_request
    r=runtime;pid,target,model=setup(r)
    sources=[create(r,pid,kind) for kind in ['video','audio']]
    incoming=[add(r,pid,source['id'],target['id']) for source in sources]
    downstream=create(r,pid);outgoing=add(r,pid,target['id'],downstream['id'])
    parts=[{'type':'text','text':'保留普通正文'}]+[{'type':'reference','referenceId':ref['id']} for ref in incoming]
    assert save(r,pid,target,model,parts,mode='image_edit',area='2K')['outcome']=='applied'
    upload=r.assets.upload(pid,'image',BytesIO(png()))
    args={'nodeId':target['id'],'importToken':upload['importToken'],'name':'material.png'}
    preview=query(r,pid,'node.import_file_preview',args)
    before=r.projects.read(pid)
    denied=r.commands.submit(request(pid,'node.import_file',{**args,'incomingPolicy':'reject','impactFingerprint':None},preview['expectedVersions']))
    assert denied['error']['code']=='REFERENCE_IMPACT_REQUIRED' and r.projects.read(pid)==before
    # A changed impact must be confirmed again, even with fresh object versions.
    assert save(r,pid,target,model,parts+[{'type':'text','text':'新的正文'}],mode='image_edit',area='2K')['outcome']=='applied'
    fresh=query(r,pid,'node.import_file_preview',args);before=r.projects.read(pid)
    stale=r.commands.submit(request(pid,'node.import_file',{**args,'incomingPolicy':'remove_confirmed',
        'impactFingerprint':preview['impactFingerprint']},fresh['expectedVersions']))
    assert stale['error']['code']=='IMPACT_CHANGED' and r.projects.read(pid)==before
    with pytest.raises(ContractError,match='INVALID_MEDIA'):
        r.assets.upload(pid,'image',BytesIO(b'not an image'))
    assert r.projects.read(pid)==before
    original=next(s for s in before['generationSpecs'] if s['id']==incoming[0]['targetSpecId'])
    result=r.commands.submit(request(pid,'node.import_file',{**args,'incomingPolicy':'remove_confirmed',
        'impactFingerprint':fresh['impactFingerprint']},fresh['expectedVersions']))
    assert result['outcome']=='applied',result
    state=r.projects.read(pid);spec=next(s for s in state['generationSpecs'] if s['id']==original['id'])
    assert state['references']==[outgoing]
    assert spec['promptParts']==[{'type':'text','text':'保留普通正文'},{'type':'text','text':'新的正文'}]
    assert all(spec[key]==original[key] for key in ['modelBinding','parameterSchemaKey','parameters'])
    assert next(n for n in state['nodes'] if n['id']==target['id'])['binding']['role']=='material'
    assert r.commands.submit(add_request(r,pid,sources[0]['id'],target['id']))['error']['code']=='CREATION_MODE_CONFLICT'
    r.projects.close_all();assert r.projects.read(pid)==state


def test_empty_and_oversized_compiled_prompt_are_rejected_before_task(runtime):
    r=runtime;pid,node,model=setup(r)
    assert save(r,pid,node,model,[])['outcome']=='applied'
    assert r.commands.submit(submission(r,pid,node['id']))['error']['code']=='INPUT_NOT_READY'
    source=create(r,pid);r.commands.submit(text_request(pid,source,'长'*32000));add(r,pid,source['id'],node['id'])
    assert save(r,pid,node,model)['outcome']=='applied'
    assert r.commands.submit(submission(r,pid,node['id']))['error']['code']=='MODEL_INPUT_TOO_LARGE'
    assert not r.projects.read(pid)['jobs']


def test_complete_multiline_remote_reason_is_redacted_without_truncation(runtime):
    r=runtime;pid,node,_=setup(r);posts=[];gets=[]
    message='第一行 <invalid> {parameter}\n'+('完整服务失败原因'*100)+'\nprivate-image-secret Bearer other-secret\n最后一行'
    transport(r,posts,gets,error=lambda req:httpx.Response(400,json={'error':{'message':message}}))
    final,_,_=launch(r,pid,node);job=final['task']['job']
    assert job['status']=='failed' and job['submission']['state']=='not_submitted'
    reason=job['error']['message'];assert reason.endswith('最后一行') and '第一行 <invalid> {parameter}\n' in reason
    assert 'private-image-secret' not in reason and 'other-secret' not in reason and len(reason)>700
    assert not r.projects.read(pid)['assets'] and not gets


def test_error_fields_multiple_reasons_plain_text_and_no_reason_fallback(runtime):
    adapter=runtime.models.adapter
    failure=adapter.remote_error({'detail':[{'msg':'第一项失败'},{'message':'第二项失败'}],
        'data':[{'error':{'message':'第三项失败'}}]}, {'apiKey':'secret'},400)
    assert failure.message=='模型服务：第一项失败\n第二项失败\n第三项失败'
    assert adapter.remote_error({'error':{'code':'only-code'}},{},403).message==adapter.error(403).message
    r=runtime;pid,node,_=setup(r);posts=[];gets=[]
    transport(r,posts,gets,error=lambda req:httpx.Response(422,text='纯文本原因\n完整最后一行'))
    final,_,_=launch(r,pid,node)
    assert final['task']['job']['error']['message']=='模型服务：纯文本原因\n完整最后一行'


def test_shared_text_error_reader_preserves_reasons_larger_than_64k(runtime):
    message='完整错误原因'*15000+'\n最后一行';adapter=runtime.models.adapter
    adapter.transport=httpx.MockTransport(lambda req:httpx.Response(400,json={'error':{'message':message}}))
    async def read():
        return [frame async for frame in adapter.stream({'providerId':'minimax','url':'https://api.minimax.cn/v1',
            'apiKey':'secret','modelName':'MiniMax-M3.1-Flash'},[{'role':'user','content':'test'}])]
    with pytest.raises(ContractError) as failure:asyncio.run(read())
    assert failure.value.message=='模型服务：'+message


@pytest.mark.parametrize('response,code',[
    ({'data':[{'error':{'message':'本张图片生成失败'}}]},'MODEL_REMOTE_ERROR'),
    ({'data':[{'url':'http://127.0.0.1/private'}]},'MODEL_RESPONSE_INVALID'),
    ({'data':[]},'MODEL_RESPONSE_INVALID')])
def test_invalid_or_failed_success_response_preserves_old_result(runtime,response,code):
    r=runtime;pid,node,_=setup(r);posts=[];gets=[]
    transport(r,posts,gets,error=lambda req:httpx.Response(200,json=response))
    final,_,_=launch(r,pid,node)
    assert final['task']['job']['status']=='failed' and final['task']['job']['error']['code']==code
    assert not gets and not r.projects.read(pid)['assets'] and not r.projects.read(pid)['resultVersions']


def test_unknown_submission_cannot_resume_or_repeat_post(runtime):
    r=runtime;pid,node,_=setup(r);posts=[];gets=[]
    def timeout(req):raise httpx.ReadTimeout('test-only')
    transport(r,posts,gets,error=timeout);final,command,receipt=launch(r,pid,node)
    assert final['task']['job']['status']=='interrupted' and final['task']['job']['submission']['state']=='unknown'
    assert not final['task']['actions']['resume']['available']
    assert r.commands.submit(command)==receipt and len(posts)==1 and not gets


def test_download_failure_reopens_and_resumes_without_key_or_regeneration(runtime):
    r=runtime;pid,node,model=setup(r);posts=[];gets=[]
    transport(r,posts,gets,download=lambda req:httpx.Response(503,json={'error':{'message':'下载暂不可用\n稍后继续'}}))
    final,command,receipt=launch(r,pid,node);jid=receipt['jobIds'][0]
    assert final['task']['job']['status']=='interrupted' and final['task']['actions']['resume']['available'],final
    r.jobs.stop();r.projects.close_all()
    fresh=create_runtime()
    try:
        transport(fresh,posts,gets)
        asyncio.run(fresh.models.action({'contractVersion':1,'action':'delete','id':model['id'],'operationId':str(uuid4()),'expectedRevision':fresh.models.listing()['revision']}))
        fresh.jobs.start();read=query(fresh,pid,'job.get',{'jobId':jid})
        assert read['task']['actions']['resume']['available']
        assert fresh.commands.submit(request(pid,'job.resume',{'jobId':jid},[version(read['task']['job'],'job')]))['outcome']=='applied'
        final=wait(fresh,pid,jid,lambda v:v['task']['job']['status']=='succeeded')
        assert len(posts)==1 and len(gets)==2 and len(fresh.projects.read(pid)['assets'])==1
        assert final['adoptions'][0]['outcome']=='retained'  # Deleted model binding remains invalid.
    finally:fresh.jobs.stop();fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()


def test_receipt_written_before_checkpoint_is_recovered_without_second_post(runtime,monkeypatch):
    r=runtime;pid,node,_=setup(r);posts=[];gets=[];transport(r,posts,gets)
    monkeypatch.setattr(r.jobs,'download_ready',lambda context:(_ for _ in ()).throw(ExecutionInterrupted()))
    final,_,receipt=launch(r,pid,node);assert final['task']['job']['status']=='interrupted'
    r.jobs.stop();r.projects.close_all();fresh=create_runtime()
    try:
        transport(fresh,posts,gets);fresh.jobs.start();jid=receipt['jobIds'][0]
        read=query(fresh,pid,'job.get',{'jobId':jid});assert read['task']['actions']['resume']['available'],read
        assert fresh.commands.submit(request(pid,'job.resume',{'jobId':jid},[version(read['task']['job'],'job')]))['outcome']=='applied'
        wait(fresh,pid,jid,lambda v:v['task']['job']['status']=='succeeded')
        assert len(posts)==len(gets)==1
    finally:fresh.jobs.stop();fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()


def test_changed_configuration_preserves_new_input_and_keeps_generated_history(runtime):
    r=runtime;pid,node,model=setup(r);posts=[];gets=[];entered=Event();release=Event()
    def response(req):
        entered.set();assert release.wait(15)
        return httpx.Response(200,json={'data':[{'url':'https://images.example/output.png'}]})
    transport(r,posts,gets,error=response);r.jobs.start();out=r.commands.submit(submission(r,pid,node['id']))
    try:
        assert entered.wait(10)
        assert save(r,pid,node,model,[{'type':'text','text':'生成期间的新提示词'}],area='2K')['outcome']=='applied'
    finally:release.set()
    final=wait(r,pid,out['jobIds'][0],lambda v:v['task']['job']['status']=='succeeded')
    assert final['adoptions'][0]['outcome']=='retained' and 'CONFIGURATION_CHANGED' in final['adoptions'][0]['reasons']
    state=r.projects.read(pid);assert len(state['resultVersions'])==1 and state['nodes'][0]['currentResultVersionId'] is None
