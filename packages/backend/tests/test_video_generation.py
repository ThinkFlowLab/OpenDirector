"""Production V2 video lifecycle with real media and isolated HTTP, no paid calls."""
import asyncio
from copy import deepcopy
from io import BytesIO
import json
import subprocess
from threading import Event
from uuid import uuid4
import wave

import httpx
import pytest
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.models.video_generation import DEFAULTS,SCHEMA_KEY,VideoExecution
from opendirector_backend.modules.jobs.executors import ExecutionInterrupted
from .test_text_generation import runtime,launch,imported
from .test_node_content import png,request,version,text_request
from .test_references import create,query,add
from .test_generation_access import submission,wait


@pytest.fixture(scope='module')
def mp4(tmp_path_factory):
    path=tmp_path_factory.mktemp('video')/'output.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=256x256:r=24','-t','2','-c:v','libx264','-pix_fmt','yuv420p','-movflags','+faststart',str(path)],check=True)
    return path.read_bytes()


def audio():
    stream=BytesIO()
    with wave.open(stream,'wb') as out:out.setnchannels(1);out.setsampwidth(2);out.setframerate(16000);out.writeframes(b'\0'*64000)
    return stream.getvalue()


def configure(r,name='MiniMax-H3-Highspeed'):
    return asyncio.run(r.models.action({'contractVersion':1,'action':'save','operationId':str(uuid4()),
        'expectedRevision':r.models.listing()['revision'],'config':{'id':None,'kind':'video','providerId':'minimax',
        'modelName':name,'keyAction':'replace','apiKey':'private-video-secret'},'testToken':None}))['catalog']['models'][-1]


def save(r,pid,node,model,parts=None,**parameters):
    base=query(r,pid,'generation.get',{'nodeId':node['id']})
    return r.commands.submit(request(pid,'generation.save',{'nodeId':node['id'],'specId':base['spec']['id'] if base['spec'] else None,
        'promptParts':parts if parts is not None else [{'type':'text','text':'海边的日落'}],
        'modelBinding':{'modelConfigId':model['id'],'modelId':model['modelName'],'capabilityKey':'minimax.video'},
        'parameterSchemaKey':SCHEMA_KEY,'parameters':{**deepcopy(DEFAULTS),**parameters}},base['expectedVersions']))


def setup(r,name='MiniMax-H3-Highspeed'):
    model=configure(r,name);pid=r.projects.create('视频生成隔离')['id'];node=create(r,pid,'video')
    assert save(r,pid,node,model)['outcome']=='applied';return pid,node,model


def transport(r,mp4,calls,*,poll=None,upload=None,submit=None,download=None):
    def handler(req):
        calls.append(req)
        if req.url.host=='video.example':
            assert 'authorization' not in req.headers
            return download(req) if download else httpx.Response(200,content=mp4)
        assert req.headers['authorization']=='Bearer private-video-secret'
        if req.url.path=='/v1/files/upload':
            assert b'video_generation_input' in req.content and 'multipart/form-data' in req.headers['content-type']
            return upload(req) if upload else httpx.Response(200,json={'file':{'file_id':'file-'+str(len(calls))}})
        if req.method=='POST':
            assert req.url.path=='/v2/video_generation'
            return submit(req) if submit else httpx.Response(200,json={'task_id':'original-video-task'})
        assert req.url.path=='/v2/query/video_generation/original-video-task'
        return poll(req) if poll else httpx.Response(200,json={'task':{'id':'original-video-task','status':'succeeded','content':{'url':'https://video.example/output.mp4?sig=private-signed-value'}}})
    r.models.adapter.transport=httpx.MockTransport(handler);VideoExecution.poll_interval=.01


def posts(calls):return [r for r in calls if r.url.path=='/v2/video_generation']


@pytest.mark.parametrize('name',['MiniMax-H3','MiniMax-H3-Highspeed','MiniMax-H3-Lite','MiniMax-H3-Max','manual-future-model'])
def test_generation_formal_output_adoption_history_replay_reopen(runtime,mp4,name):
    r=runtime;pid,node,model=setup(r,name);calls=[];transport(r,mp4,calls)
    final,command,receipt=launch(r,pid,node)
    assert final['task']['job']['status']=='succeeded',final['task']['job'].get('error')
    assert final['adoptions'][0]['outcome']=='adopted'
    body=json.loads(posts(calls)[0].content)
    expected={'model':name,'content':[{'type':'text','text':'海边的日落'}],'ratio':'16:9','resolution':'768P','duration':5,'aigc_watermark':False,'response_format':'task'}
    if name=='MiniMax-H3-Max':expected['extra']={'prompt_expansion_mode':'balanced'}
    assert body==expected and len(posts(calls))==1
    assert final['inputSnapshot']['configuration']['spec']['parameters']==DEFAULTS
    asset=r.projects.read(pid)['assets'][0];assert asset['metadata']['mimeType']=='video/mp4' and asset['metadata']['width']==256
    assert r.commands.submit(command)==receipt
    encoded=json.dumps(final);assert 'private-video-secret' not in encoded and 'private-signed-value' not in encoded
    detail=query(r,pid,'node.result_detail',{'nodeId':node['id'],'resultVersionId':final['task']['job']['outputs'][0]['resultVersionId']})
    assert detail['snapshot']['configuration']['spec']['parameters']==DEFAULTS
    r.projects.close_all();assert query(r,pid,'job.get',{'jobId':receipt['jobIds'][0]})==final


@pytest.mark.parametrize('mode,kinds',[('frames',['image']),('frames',['image','text','image']),('reference',['image','video','audio','text'])])
def test_frozen_bytes_files_roles_order_prompt_all_references(runtime,mp4,mode,kinds):
    r=runtime;pid,node,model=setup(r);refs=[]
    for i,kind in enumerate(kinds):
        raw={'image':png(256+i*16,256),'video':mp4,'audio':audio(),'text':b'actual text reference'}[kind]
        if kind=='text':
            source=create(r,pid);assert r.commands.submit(text_request(pid,source,'actual text reference'))['outcome']=='applied'
        else:source=imported(r,pid,kind,raw,'reference.'+{'image':'png','video':'mp4','audio':'wav'}[kind])
        refs.append(add(r,pid,source['id'],node['id']))
    assert save(r,pid,node,model,[{'type':'text','text':'参考'}, {'type':'reference','referenceId':refs[0]['id']},{'type':'reference','referenceId':refs[0]['id']}],mode=mode,ratio='adaptive')['outcome']=='applied'
    calls=[];transport(r,mp4,calls);final,_,_=launch(r,pid,node);assert final['task']['job']['status']=='succeeded',final['task']['job'].get('error')
    body=json.loads(posts(calls)[0].content);media=body['content'][1:]
    assert final['inputSnapshot']['configuration']['requestMapping']['route']==mode
    expected=['first_frame','last_frame'][:kinds.count('image')] if mode=='frames' else ['reference_'+k for k in kinds if k!='text']
    assert [m['role'] for m in media]==expected
    assert len([r for r in calls if r.url.path.endswith('/files/upload')])==len(media)
    assert all(v[v['type']]['url'].startswith('mm_file://file-') for v in media)
    assert body['content'][0]['text'].startswith('参考图片1图片1')
    if 'text' in kinds:assert 'actual text reference' in body['content'][0]['text']


@pytest.mark.parametrize('name,resolutions,minimum',[('MiniMax-H3',['768P','2K'],4),('MiniMax-H3-Highspeed',['480P','768P'],4),('MiniMax-H3-Lite',['480P','768P'],4),('MiniMax-H3-Max',['480P','768P'],5)])
def test_dynamic_capability_context_boundaries_and_readonly(runtime,name,resolutions,minimum):
    r=runtime;pid,node,model=setup(r,name);before=deepcopy(r.projects.read(pid))
    def capability(**parameters):return query(r,pid,'generation.catalog',{'nodeId':node['id'],'parameters':parameters})['items'][0]['capabilities'][0]
    c=capability();assert c['parameterSchema']['properties']['resolution']['enum']==resolutions
    assert c['parameterSchema']['properties']['duration']['minimum']==minimum
    assert 'adaptive' not in c['parameterSchema']['properties']['ratio']['enum']
    assert capability(mode='frames')['parameterSchema']['properties']['ratio']['enum']==['adaptive']
    assert r.projects.read(pid)==before
    for duration in [minimum,15]:assert save(r,pid,node,model,duration=duration,resolution=resolutions[-1])['outcome']=='applied'
    for patch in [{'duration':minimum-1},{'duration':16},{'duration':5.5},{'mode':'frames','ratio':'16:9'},{'n':2},{'prompt_expansion_mode':'off'}]:
        out=save(r,pid,node,model,**patch);assert out['outcome']=='rejected' and out['error']['code']=='INVALID_PARAMETERS',out
    source=imported(r,pid,'image',png(256,256),'a.png');add(r,pid,source['id'],node['id'])
    assert ('adaptive' in capability()['parameterSchema']['properties']['ratio']['enum'])==(name!='MiniMax-H3-Lite')


@pytest.mark.parametrize('mode,kind,code',[('frames',None,'MODEL_INPUT_NOT_SUPPORTED'),('frames','video','MODEL_INPUT_NOT_SUPPORTED'),('reference','audio','MODEL_INPUT_NOT_SUPPORTED'),('reference','small','MODEL_INPUT_NOT_SUPPORTED')])
def test_illegal_references_do_not_admit_or_delete_anything(runtime,mp4,mode,kind,code):
    r=runtime;pid,node,model=setup(r)
    if kind:
        typ='image' if kind=='small' else kind;source=imported(r,pid,typ,{'small':png(128,128),'video':mp4,'audio':audio()}[kind],'input');add(r,pid,source['id'],node['id'])
    assert save(r,pid,node,model,mode=mode,ratio='adaptive' if mode=='frames' else '16:9')['outcome']=='applied'
    before=r.projects.read(pid);out=r.commands.submit(submission(r,pid,node['id']))
    assert out['outcome']=='rejected' and out['error']['code']==code and r.projects.read(pid)==before


def resume(r,pid,jid):
    read=query(r,pid,'job.get',{'jobId':jid});out=r.commands.submit(request(pid,'job.resume',{'jobId':jid},[version(read['task']['job'],'job')]))
    assert out['outcome']=='applied',out
    return wait(r,pid,jid,lambda v:v['task']['job']['status']=='succeeded')


def test_query_interruption_resume_original_task_and_poll_progress(runtime,mp4):
    r=runtime;pid,node,_=setup(r);calls=[]
    transport(r,mp4,calls,poll=lambda req:httpx.Response(503,json={'error':{'message':'查询失败\n完整原因'}}))
    final,_,receipt=launch(r,pid,node);job=final['task']['job'];assert job['status']=='interrupted' and job['submission']['remoteTaskId']=='original-video-task'
    assert final['task']['actions']['resume']['available'] and not final['task']['actions']['cancel']['available']
    transport(r,mp4,calls);resume(r,pid,job['id']);assert len(posts(calls))==1


def test_download_reopen_delete_configuration_resume_does_not_regenerate(runtime,mp4):
    r=runtime;pid,node,model=setup(r);calls=[]
    transport(r,mp4,calls,download=lambda req:httpx.Response(503,json={'error':{'message':'下载失败'}}))
    final,_,receipt=launch(r,pid,node);assert final['task']['job']['status']=='interrupted',final
    r.jobs.stop();r.projects.close_all();fresh=create_runtime()
    try:
        transport(fresh,mp4,calls)
        asyncio.run(fresh.models.action({'contractVersion':1,'action':'delete','id':model['id'],'operationId':str(uuid4()),'expectedRevision':fresh.models.listing()['revision']}))
        fresh.jobs.start();read=query(fresh,pid,'job.get',{'jobId':receipt['jobIds'][0]});assert not read['task']['actions']['reconcile']['available']
        final=resume(fresh,pid,receipt['jobIds'][0]);assert len(posts(calls))==1
        assert final['adoptions'][0]['outcome']=='retained'
    finally:fresh.jobs.stop();fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()


def test_upload_failure_resume_reuses_successful_uploads(runtime,mp4):
    r=runtime;pid,node,model=setup(r)
    for i in range(2):
        source=imported(r,pid,'image',png(256+i*16,256),'a.png');add(r,pid,source['id'],node['id'])
    assert save(r,pid,node,model,mode='frames',ratio='adaptive')['outcome']=='applied'
    calls=[];count=[0]
    def upload(req):
        count[0]+=1
        return httpx.Response(200,json={'file':{'file_id':'cached-first'}}) if count[0]==1 else httpx.Response(503,json={'error':{'message':'上传失败'}})
    transport(r,mp4,calls,upload=upload);final,_,receipt=launch(r,pid,node)
    assert final['task']['job']['status']=='interrupted' and not posts(calls),final
    transport(r,mp4,calls);resume(r,pid,receipt['jobIds'][0]);assert len([r for r in calls if r.url.path.endswith('/files/upload')])==3 and len(posts(calls))==1


def test_unknown_submission_never_reposts_and_complete_errors(runtime,mp4):
    r=runtime;pid,node,_=setup(r);calls=[]
    def timeout(req):raise httpx.ReadTimeout('test-only')
    transport(r,mp4,calls,submit=timeout);final,command,receipt=launch(r,pid,node)
    assert final['task']['job']['status']=='interrupted' and final['task']['job']['submission']['state']=='unknown',final
    assert not final['task']['actions']['resume']['available'] and len(posts(calls))==1
    assert r.commands.submit(command)==receipt
    read=final['task']['job'];out=r.commands.submit(request(pid,'job.reconcile',{'jobId':read['id']},[version(read,'job')]))
    assert out['outcome']=='applied';wait(r,pid,read['id'],lambda v:v['task']['job']['controlRequests'][-1]['state'] in {'unknown','failed','completed'})
    assert len(posts(calls))==1


def test_full_remote_failure_and_configuration_change_retains_output(runtime,mp4):
    r=runtime;pid,node,model=setup(r);calls=[];reason='第一行\n'+('完整原因'*300)+'\n最后一行 private-video-secret'
    transport(r,mp4,calls,poll=lambda req:httpx.Response(200,json={'task':{'id':'original-video-task','status':'failed','error':{'message':reason}}}))
    final,_,_=launch(r,pid,node);job=final['task']['job'];assert job['status']=='failed',final
    assert '第一行\n' in job['error']['message'] and '最后一行' in job['error']['message'] and 'private-video-secret' not in job['error']['message']
    entered=Event();release=Event()
    def poll(req):
        entered.set();assert release.wait(10)
        return httpx.Response(200,json={'task':{'id':'original-video-task','status':'succeeded','content':{'url':'https://video.example/output.mp4'}}})
    transport(r,mp4,calls,poll=poll);receipt=r.commands.submit(submission(r,pid,node['id']))
    try:
        assert entered.wait(10);assert save(r,pid,node,model,[{'type':'text','text':'用户新输入'}])['outcome']=='applied'
    finally:release.set()
    final=wait(r,pid,receipt['jobIds'][0],lambda v:v['task']['job']['status']=='succeeded')
    assert final['adoptions'][0]['outcome']=='retained' and 'CONFIGURATION_CHANGED' in final['adoptions'][0]['reasons']


def test_persisted_task_receipt_reconciles_delivery_gap_without_second_create(runtime,mp4,monkeypatch):
    r=runtime;pid,node,_=setup(r);calls=[];transport(r,mp4,calls);original=r.jobs.submission
    def gap(context,state,remote_id):
        if state=='accepted':raise ExecutionInterrupted()
        return original(context,state,remote_id)
    monkeypatch.setattr(r.jobs,'submission',gap)
    final,_,receipt=launch(r,pid,node);jid=receipt['jobIds'][0]
    assert final['task']['job']['submission']['state']=='unknown' and len(posts(calls))==1
    monkeypatch.setattr(r.jobs,'submission',original)
    job=final['task']['job'];out=r.commands.submit(request(pid,'job.reconcile',{'jobId':jid},[version(job,'job')]))
    assert out['outcome']=='applied'
    ready=wait(r,pid,jid,lambda v:v['task']['actions']['resume']['available'])
    assert ready['task']['job']['submission']['remoteTaskId']=='original-video-task'
    resume(r,pid,jid);assert len(posts(calls))==1


def test_download_receipt_gap_restart_recovers_original_result(runtime,mp4,monkeypatch):
    r=runtime;pid,node,_=setup(r);calls=[];transport(r,mp4,calls)
    monkeypatch.setattr(r.jobs,'download_ready',lambda context:(_ for _ in ()).throw(ExecutionInterrupted()))
    final,_,receipt=launch(r,pid,node);assert final['task']['job']['status']=='interrupted'
    r.jobs.stop();r.projects.close_all();fresh=create_runtime()
    try:
        transport(fresh,mp4,calls);fresh.jobs.start();resume(fresh,pid,receipt['jobIds'][0]);assert len(posts(calls))==1
    finally:fresh.jobs.stop();fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()


@pytest.mark.parametrize('mutation', ['duration','dimensions','size','fps','format','count','total-duration'])
def test_media_limits_checked_before_any_upload(mutation):
    from opendirector_backend.modules.models.video_generation import validate_content
    from opendirector_backend.kernel.commands import Rejection
    base={'referenceId':'ref','asset':{'kind':'video'},'sourceTrace':{'title':'原始参考'},'metadata':{
        'mimeType':'video/mp4','sizeBytes':1000,'width':256,'height':256,'duration':{'ticks':2,'ticksPerSecond':1},'frameRate':{'numerator':24,'denominator':1}}}
    rows=[deepcopy(base)]
    if mutation=='duration':rows[0]['metadata']['duration']['ticks']=1
    elif mutation=='dimensions':rows[0]['metadata']['width']=128
    elif mutation=='size':rows[0]['metadata']['sizeBytes']=51*1024**2
    elif mutation=='fps':rows[0]['metadata']['frameRate']['numerator']=10
    elif mutation=='format':rows[0]['metadata']['mimeType']='video/webm'
    elif mutation=='count':rows=[deepcopy(base) for _ in range(4)]
    else:rows=[deepcopy(base) for _ in range(2)];[r['metadata']['duration'].update(ticks=10) for r in rows]
    with pytest.raises(Rejection):validate_content({'modelName':'MiniMax-H3','generationSpec':{'parameters':DEFAULTS}},rows)


def test_unsaved_catalog_invalid_mode_is_only_read_context(runtime):
    r=runtime;pid,node,_=setup(r);before=r.projects.read(pid)
    value=query(r,pid,'generation.catalog',{'nodeId':node['id'],'parameters':{'mode':{'invalid':True}}})
    assert value['items'][0]['capabilities'][0]['defaults']['mode']=='reference' and r.projects.read(pid)==before


def test_stopped_success_response_retains_private_task_handoff(runtime,mp4,monkeypatch):
    r=runtime;pid,node,_=setup(r);calls=[];original=VideoExecution.write;failed=[False];transport(r,mp4,calls)
    def stopped(self,context,name,**values):
        if name=='task':
            check=context.check_stop
            context.check_stop=lambda:(_ for _ in ()).throw(ExecutionInterrupted())
            try:original(self,context,name,**values)
            finally:context.check_stop=check
            failed[0]=True;raise ExecutionInterrupted()
        return original(self,context,name,**values)
    monkeypatch.setattr(VideoExecution,'write',stopped)
    final,_,receipt=launch(r,pid,node);assert failed[0] and final['task']['job']['submission']['state']=='unknown'
    monkeypatch.setattr(VideoExecution,'write',original);job=final['task']['job']
    assert r.commands.submit(request(pid,'job.reconcile',{'jobId':job['id']},[version(job,'job')]))['outcome']=='applied'
    wait(r,pid,job['id'],lambda v:v['task']['actions']['resume']['available']);resume(r,pid,job['id']);assert len(posts(calls))==1


@pytest.mark.parametrize('change',['expired','connection_mismatch'])
def test_upload_cache_expiration_and_identity_are_checked_before_generation(runtime,mp4,change):
    r=runtime;pid,node,model=setup(r)
    for i in range(2):
        source=imported(r,pid,'image',png(256+i*16,256),'a.png');add(r,pid,source['id'],node['id'])
    assert save(r,pid,node,model,mode='frames',ratio='adaptive')['outcome']=='applied'
    calls=[];count=[0]
    def upload(req):
        count[0]+=1
        return httpx.Response(200,json={'file':{'file_id':'first-upload'}}) if count[0]==1 else httpx.Response(503,json={'error':{'message':'暂时失败'}})
    transport(r,mp4,calls,upload=upload);final,_,receipt=launch(r,pid,node);jid=receipt['jobIds'][0]
    directory=r.jobs.outputs.directory(pid).parent/'video-responses';path=next(directory.glob(jid+'.upload-*.json'));value=json.loads(path.read_bytes())
    if change=='expired':value['expiresAt']=0
    else:value['connectionId']=str(uuid4())
    path.write_text(json.dumps(value));transport(r,mp4,calls)
    job=final['task']['job'];assert r.commands.submit(request(pid,'job.resume',{'jobId':jid},[version(job,'job')]))['outcome']=='applied'
    final=wait(r,pid,jid,lambda v:v['task']['job']['status'] in {'succeeded','failed'})
    if change=='expired':assert final['task']['job']['status']=='succeeded' and len(posts(calls))==1 and len([req for req in calls if req.url.path.endswith('/files/upload')])==4
    else:assert final['task']['job']['error']['code']=='INPUT_CHANGED' and not posts(calls)


def test_paused_upload_can_be_cancelled_locally_without_remote_delete(runtime,mp4):
    r=runtime;pid,node,model=setup(r);source=imported(r,pid,'image',png(256,256),'first.png');add(r,pid,source['id'],node['id'])
    assert save(r,pid,node,model,mode='frames',ratio='adaptive')['outcome']=='applied'
    calls=[];transport(r,mp4,calls,upload=lambda req:httpx.Response(503,json={'error':{'message':'上传暂停'}}))
    final,_,receipt=launch(r,pid,node);assert final['task']['actions']['cancel']['available']
    job=final['task']['job'];out=r.commands.submit(request(pid,'job.cancel',{'jobId':job['id']},[version(job,'job')]))
    assert out['outcome']=='applied' and query(r,pid,'job.get',{'jobId':job['id']})['task']['job']['status']=='cancelled'
    assert not posts(calls) and all(req.method!='DELETE' for req in calls)


def test_invalid_private_download_basis_does_not_escape_recovery_or_regenerate(runtime,mp4):
    from opendirector_contracts import ContractError
    r=runtime;pid,node,_=setup(r);calls=[]
    transport(r,mp4,calls,download=lambda req:httpx.Response(503,json={'error':{'message':'下载暂停'}}))
    final,_,receipt=launch(r,pid,node);r.jobs.stop();jid=receipt['jobIds'][0]
    path=r.jobs.outputs.directory(pid).parent/'video-responses'/(jid+'.download.json');value=json.loads(path.read_bytes());value['url']='http://localhost/private';path.write_text(json.dumps(value))
    with pytest.raises(ContractError,match='OUTPUT_RECOVERY_FAILED'):VideoExecution(r.models,r.jobs).recover_download(final['task']['job'],final['inputSnapshot'])
    r.projects.close_all();fresh=create_runtime()
    try:
        transport(fresh,mp4,calls);fresh.jobs.start();read=query(fresh,pid,'job.get',{'jobId':jid})
        assert read['task']['job']['error']['code']=='OUTPUT_RECOVERY_FAILED' and not read['task']['actions']['resume']['available']
        assert len(posts(calls))==1
    finally:fresh.jobs.stop();fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()
