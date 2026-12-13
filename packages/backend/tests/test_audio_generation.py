"""Production speech adapter, official voice filtering, real audio and task recovery."""
import asyncio
from copy import deepcopy
import json
from threading import Event
from uuid import uuid4

import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.models.audio_generation import DEFAULTS,SCHEMA_KEY
from opendirector_backend.modules.models.audio_voices import VOICES,DEFAULT_VOICE
from opendirector_backend.modules.jobs.executors import ExecutionInterrupted
from .test_text_generation import runtime,launch,imported
from .test_node_content import request,version,text_request,png
from .test_references import create,query,add
from .test_generation_access import submission,wait
from .test_audio_waveform import audio_bytes


def configure(r,name='speech-2.8-hd'):
    return asyncio.run(r.models.action({'contractVersion':1,'action':'save','operationId':str(uuid4()),
        'expectedRevision':r.models.listing()['revision'],'config':{'id':None,'kind':'audio','providerId':'minimax',
        'modelName':name,'keyAction':'replace','apiKey':'private-audio-secret'},'testToken':None}))['catalog']['models'][-1]


def save(r,pid,node,model,parts=None,**parameters):
    base=query(r,pid,'generation.get',{'nodeId':node['id']})
    return r.commands.submit(request(pid,'generation.save',{'nodeId':node['id'],'specId':base['spec']['id'] if base['spec'] else None,
        'promptParts':parts if parts is not None else [{'type':'text','text':'欢迎来到 OpenDirector。'}],
        'modelBinding':{'modelConfigId':model['id'],'modelId':model['modelName'],'capabilityKey':'minimax.audio'},
        'parameterSchemaKey':SCHEMA_KEY,'parameters':{**deepcopy(DEFAULTS),**parameters}},base['expectedVersions']))


def setup(r,name='speech-2.8-hd'):
    model=configure(r,name);pid=r.projects.create('音频生成隔离')['id'];node=create(r,pid,'audio')
    assert save(r,pid,node,model)['outcome']=='applied';return pid,node,model


def transport(r,calls,*,error=None,download=None,voices=None):
    def handler(req):
        calls.append((req.method,str(req.url),json.loads(req.content) if req.method=='POST' else None))
        if req.method=='POST':
            assert req.headers['authorization']=='Bearer private-audio-secret'
            if req.url.path.endswith('/get_voice'):
                assert json.loads(req.content)=={'voice_type':'system'}
                return voices(req) if voices else httpx.Response(200,json={'base_resp':{'status_code':0},'system_voice':[
                    {'voice_id':i,'voice_name':n} for i,n in reversed(VOICES)]+[{'voice_id':'outside-six','voice_name':'不开放'}]})
            assert req.url.path=='/v1/t2a_v2'
            if error:return error(req)
            return httpx.Response(200,json={'base_resp':{'status_code':0},'data':{'status':2,'audio':'https://audio.example/output.mp3?signature=private-signed-value'},'trace_id':'speech-trace'})
        assert 'authorization' not in req.headers
        return download(req) if download else httpx.Response(200,content=audio_bytes())
    r.models.adapter.transport=httpx.MockTransport(handler)


def posts(calls):return [c for c in calls if c[1].endswith('/t2a_v2')]


@pytest.mark.parametrize('name',['speech-2.8-hd','speech-2.8-turbo','manual-speech-alias'])
def test_audio_generation_defaults_formal_output_history_and_replay(runtime,name):
    r=runtime;pid,node,model=setup(r,name);calls=[];transport(r,calls)
    result,command,receipt=launch(r,pid,node)
    assert result['task']['job']['status']=='succeeded',result
    assert result['adoptions'][0]['outcome']=='adopted'
    _,url,body=posts(calls)[0]
    assert url=='https://api.minimax.cn/v1/t2a_v2'
    assert body=={'model':name,'text':'欢迎来到 OpenDirector。','stream':False,'output_format':'url','subtitle_enable':False,
        'voice_setting':{'voice_id':DEFAULT_VOICE,'speed':1,'vol':1,'pitch':0},
        'audio_setting':{'sample_rate':32000,'bitrate':128000,'format':'mp3','channel':1}}
    assert result['inputSnapshot']['configuration']['spec']['parameters']==DEFAULTS
    output=result['task']['job']['outputs'][0];aid=output['asset']['assetId'];rid=output['resultVersionId']
    detail=query(r,pid,'node.result_detail',{'nodeId':node['id'],'resultVersionId':rid})
    assert detail['snapshot']['configuration']['spec']['parameters']['voice_id']==DEFAULT_VOICE
    asset=next(a for a in r.projects.read(pid)['assets'] if a['id']==aid)
    assert asset['kind']=='audio' and asset['metadata']['duration']['ticks']>0
    assert len(r.waveforms.read(pid,aid)['waveform']['peaks'])>0
    assert r.commands.submit(command)==receipt and len(posts(calls))==1
    assert 'private-audio-secret' not in json.dumps(r.projects.read(pid)) and 'private-signed-value' not in json.dumps(result)
    r.projects.close_all();assert query(r,pid,'job.get',{'jobId':receipt['jobIds'][0]})==result


def test_official_voices_are_filtered_cached_and_scoped_by_credentials(runtime):
    r=runtime;model=configure(r);calls=[];transport(r,calls);before=r.models.listing()
    value={'contractVersion':1,'action':'voices','id':model['id']}
    first=asyncio.run(r.models.action(value));assert [(row['id'],row['name']) for row in first['voices']]==list(VOICES)
    assert first['defaultVoiceId']==DEFAULT_VOICE and asyncio.run(r.models.action(value))==first
    assert len(calls)==1 and r.models.listing()==before
    # A credential edit must not reuse the preceding connection’s voice cache.
    new=deepcopy(before['models'][0]);new_id=new['id']
    asyncio.run(r.models.action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':before['revision'],
        'config':{'id':new_id,'kind':'audio','providerId':'minimax','modelName':'renamed','keyAction':'replace','apiKey':'replacement-audio-secret'},'testToken':None}))
    def fail(req):
        assert req.headers['authorization']=='Bearer replacement-audio-secret'
        return httpx.Response(401,json={'base_resp':{'status_code':1004,'status_msg':'无效 replacement-audio-secret'}})
    r.models.adapter.transport=httpx.MockTransport(fail)
    with pytest.raises(ContractError) as failed:asyncio.run(r.models.action(value))
    assert 'replacement-audio-secret' not in failed.value.message
    pid=r.projects.create('查询不产生任务')['id'];assert not r.projects.read(pid)['jobs']


@pytest.mark.parametrize('parameters',[{'voice_id':'outside-six'},{'speed':2},{'stream':True},{'format':'wav'},{'output_format':'hex'}])
def test_hidden_or_unsupported_parameters_reject_before_write(runtime,parameters):
    r=runtime;pid,node,model=setup(r);before=r.projects.read(pid)
    result=save(r,pid,node,model,**parameters)
    assert result['outcome']=='rejected' and result['error']['code']=='INVALID_PARAMETERS' and r.projects.read(pid)==before


def test_reference_text_expands_inline_repeats_inline_and_appends_unmarked_in_order(runtime):
    r=runtime;pid,node,model=setup(r);sources=[]
    for text in ['第一段','第二段','第三段']:
        source=create(r,pid);assert r.commands.submit(text_request(pid,source,text))['outcome']=='applied'
        sources.append(add(r,pid,source['id'],node['id']))
    ra,rb,rc=sources
    parts=[{'type':'text','text':'开头：'},{'type':'reference','referenceId':rb['id']},
        {'type':'text','text':'。再读：'},{'type':'reference','referenceId':rb['id']}]
    assert save(r,pid,node,model,parts,voice_id=VOICES[0][0])['outcome']=='applied'
    calls=[];transport(r,calls);result,_,_=launch(r,pid,node)
    assert result['task']['job']['status']=='succeeded',result
    assert posts(calls)[0][2]['text']=='开头：第二段。再读：第二段\n第一段\n第三段'
    assert posts(calls)[0][2]['voice_setting']['voice_id']==VOICES[0][0]
    # Removing just the body token moves the still-connected reference to the end.
    assert save(r,pid,node,model,[])['outcome']=='applied'
    result,_,_=launch(r,pid,node);assert result['task']['job']['status']=='succeeded'
    assert posts(calls)[1][2]['text']=='第一段\n第二段\n第三段'


def test_empty_and_expanded_3000_3001_unicode_boundary_reject_without_task(runtime):
    r=runtime;pid,node,model=setup(r);calls=[];transport(r,calls)
    assert save(r,pid,node,model,[])['outcome']=='applied'
    assert r.commands.submit(submission(r,pid,node['id']))['error']['code']=='INPUT_NOT_READY'
    text=create(r,pid);assert r.commands.submit(text_request(pid,text,'好'*2999+'😀'))['outcome']=='applied'
    ref=add(r,pid,text['id'],node['id']);parts=[{'type':'reference','referenceId':ref['id']}]
    assert save(r,pid,node,model,parts)['outcome']=='applied'
    result,_,_=launch(r,pid,node);assert result['task']['job']['status']=='succeeded'
    before=len(r.projects.read(pid)['jobs']);assert len(posts(calls)[0][2]['text'])==3000
    assert save(r,pid,node,model,[{'type':'text','text':'多'},*parts])['outcome']=='applied'
    assert r.commands.submit(submission(r,pid,node['id']))['error']['code']=='MODEL_INPUT_TOO_LARGE'
    assert len(r.projects.read(pid)['jobs'])==before and len(posts(calls))==1


def test_legal_canvas_media_reference_is_preserved_but_rejected_before_task(runtime):
    r=runtime;pid,node,model=setup(r);source=imported(r,pid,'image',png(128,128),'reference.png');ref=add(r,pid,source['id'],node['id'])
    assert save(r,pid,node,model,[{'type':'reference','referenceId':ref['id']}])['outcome']=='applied'
    before=r.projects.read(pid);calls=[];transport(r,calls)
    out=r.commands.submit(submission(r,pid,node['id']))
    assert out['outcome']=='rejected' and out['error']['code']=='MODEL_INPUT_NOT_SUPPORTED' and '请重新调整参考内容' in out['error']['message']
    assert r.projects.read(pid)==before and calls==[]


def test_missing_voice_and_query_failure_cannot_submit_paid_request(runtime):
    r=runtime;pid,node,model=setup(r);calls=[]
    transport(r,calls,voices=lambda req:httpx.Response(200,json={'base_resp':{'status_code':0},'system_voice':[]}))
    result,_,_=launch(r,pid,node);assert result['task']['job']['error']['code']=='MODEL_VOICE_UNAVAILABLE'
    assert result['task']['job']['submission']['state']=='not_submitted' and not posts(calls)


def test_full_remote_errors_are_redacted_and_unknown_submissions_are_not_retried(runtime):
    r=runtime;pid,node,_=setup(r);calls=[]
    reason='第一行 <invalid>\n'+('完整服务原因'*100)+'\nprivate-audio-secret\n最后一行'
    transport(r,calls,error=lambda req:httpx.Response(200,json={'base_resp':{'status_code':1004,'status_msg':reason},'data':None}))
    result,_,_=launch(r,pid,node);job=result['task']['job']
    assert job['status']=='failed' and job['submission']['state']=='not_submitted'
    assert job['error']['message'].endswith('最后一行') and 'private-audio-secret' not in job['error']['message']
    def timeout(req):raise httpx.ReadTimeout('isolated')
    transport(r,calls,error=timeout);result,command,receipt=launch(r,pid,node)
    assert result['task']['job']['status']=='interrupted' and result['task']['job']['submission']['state']=='unknown'
    assert not result['task']['actions']['resume']['available'] and r.commands.submit(command)==receipt and len(posts(calls))==2


def test_download_resume_after_reopen_and_model_deletion_never_regenerates(runtime):
    r=runtime;pid,node,model=setup(r);calls=[]
    transport(r,calls,download=lambda req:httpx.Response(503,json={'error':{'message':'稍后继续下载'}}))
    result,_,receipt=launch(r,pid,node);jid=receipt['jobIds'][0]
    assert result['task']['job']['status']=='interrupted' and result['task']['actions']['resume']['available']
    r.jobs.stop();r.projects.close_all();fresh=create_runtime()
    try:
        transport(fresh,calls);asyncio.run(fresh.models.action({'contractVersion':1,'action':'delete','id':model['id'],
            'operationId':str(uuid4()),'expectedRevision':fresh.models.listing()['revision']}))
        fresh.jobs.start();read=query(fresh,pid,'job.get',{'jobId':jid})
        assert fresh.commands.submit(request(pid,'job.resume',{'jobId':jid},[version(read['task']['job'],'job')]))['outcome']=='applied'
        final=wait(fresh,pid,jid,lambda v:v['task']['job']['status']=='succeeded')
        assert len(posts(calls))==1 and final['adoptions'][0]['outcome']=='retained'
    finally:fresh.jobs.stop();fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()


def test_durable_receipt_before_checkpoint_recovers_without_second_synthesis(runtime,monkeypatch):
    r=runtime;pid,node,_=setup(r);calls=[];transport(r,calls)
    monkeypatch.setattr(r.jobs,'download_ready',lambda c:(_ for _ in ()).throw(ExecutionInterrupted()))
    result,_,receipt=launch(r,pid,node);assert result['task']['job']['status']=='interrupted'
    r.jobs.stop();r.projects.close_all();fresh=create_runtime()
    try:
        transport(fresh,calls);fresh.jobs.start();jid=receipt['jobIds'][0];read=query(fresh,pid,'job.get',{'jobId':jid})
        assert read['task']['actions']['resume']['available']
        assert fresh.commands.submit(request(pid,'job.resume',{'jobId':jid},[version(read['task']['job'],'job')]))['outcome']=='applied'
        wait(fresh,pid,jid,lambda v:v['task']['job']['status']=='succeeded');assert len(posts(calls))==1
    finally:fresh.jobs.stop();fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()


def test_expired_download_reports_expiry_and_never_reposts(runtime):
    r=runtime;pid,node,_=setup(r);calls=[]
    transport(r,calls,download=lambda req:httpx.Response(503))
    result,_,receipt=launch(r,pid,node);jid=receipt['jobIds'][0]
    path=r.jobs.outputs.directory(pid).parent/'audio-responses'/(jid+'.json');value=json.loads(path.read_text());value['expiresAt']=1;path.write_text(json.dumps(value))
    read=query(r,pid,'job.get',{'jobId':jid});assert r.commands.submit(request(pid,'job.resume',{'jobId':jid},[version(read['task']['job'],'job')]))['outcome']=='applied'
    final=wait(r,pid,jid,lambda v:v['task']['job']['status']=='failed')
    assert final['task']['job']['error']['code']=='MODEL_DOWNLOAD_EXPIRED' and len(posts(calls))==1


def test_late_audio_keeps_frozen_voice_and_is_retained_when_node_configuration_changes(runtime):
    r=runtime;pid,node,model=setup(r);calls=[];entered=Event();release=Event()
    def response(req):
        entered.set();assert release.wait(15)
        return httpx.Response(200,json={'base_resp':{'status_code':0},'data':{'status':2,'audio':'https://audio.example/late.mp3'}})
    transport(r,calls,error=response);r.jobs.start();receipt=r.commands.submit(submission(r,pid,node['id']))
    try:
        assert entered.wait(10)
        assert save(r,pid,node,model,voice_id=VOICES[0][0])['outcome']=='applied'
    finally:release.set()
    final=wait(r,pid,receipt['jobIds'][0],lambda v:v['task']['job']['status']=='succeeded')
    assert posts(calls)[0][2]['voice_setting']['voice_id']==DEFAULT_VOICE and final['adoptions'][0]['outcome']=='retained'
    assert final['inputSnapshot']['configuration']['spec']['parameters']['voice_id']==DEFAULT_VOICE


@pytest.mark.parametrize('value',[{'base_resp':None,'system_voice':[]},{'base_resp':{'status_code':0},'system_voice':[{'voice_id':'same'},{'voice_id':'same'}]}])
def test_malformed_voice_directory_is_not_cached_or_presented_as_available(runtime,value):
    r=runtime;model=configure(r);seen=[]
    r.models.adapter.transport=httpx.MockTransport(lambda req:(seen.append(req) or httpx.Response(200,json=value)))
    for _ in range(2):
        with pytest.raises(ContractError,match='MODEL_RESPONSE_INVALID'):
            asyncio.run(r.models.action({'contractVersion':1,'action':'voices','id':model['id']}))
    assert len(seen)==2


def test_voice_query_configuration_change_does_not_return_stale_identity(runtime):
    r=runtime;model=configure(r)
    def response(req):
        r.models.mutate({'contractVersion':1,'action':'delete','id':model['id'],'operationId':str(uuid4()),'expectedRevision':r.models.listing()['revision']})
        return httpx.Response(200,json={'base_resp':{'status_code':0},'system_voice':[{'voice_id':i} for i,n in VOICES]})
    r.models.adapter.transport=httpx.MockTransport(response)
    with pytest.raises(ContractError,match='MODEL_CONFIG_NOT_FOUND'):
        asyncio.run(r.models.action({'contractVersion':1,'action':'voices','id':model['id']}))
