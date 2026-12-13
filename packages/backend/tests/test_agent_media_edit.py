"""Agent local edits over real M5 files, frozen evidence and formal Jobs."""
from copy import deepcopy
import subprocess
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.media_tools import normalize,time_ticks
from .test_text_generation import runtime,imported
from .test_node_content import png,request,version
from .test_references import query,create
from .test_video_generation import mp4
from .test_agent_generation import agent,ok,invoke


def context(h,nid):return ok(h,'media_edit_context',dict(nodeId=nid))


def test_edit_context_is_bounded_readonly_and_has_distinct_frozen_basis(runtime):
    r=runtime;pid=r.projects.create('编辑读取')['id'];n=imported(r,pid,'image',png(120,80),'source.png');h=agent(r,pid);before=deepcopy(r.projects.read(pid))
    out=context(h,n['id']);assert out['basisRef'] and out['data']['geometry']['width']==120
    assert out['data']['node']['creationMode']=='material' and r.projects.read(pid)==before
    args=dict(nodeId=n['id'],basisRef=out['basisRef'],operation=dict(key='image.transform',rotation=90,aspectRatio='1:1'))
    b=r.agent_tools.media.basis(pid,h['run']['runId'],args)['snapshot']
    op=normalize(b['context'],b['frameBounds'],args['operation']);assert op['rectangle']==dict(x=0,y=20,width=80,height=80)
    wrong=ok(h,'node_read',dict(nodeId=n['id']))
    with pytest.raises(ContractError,match='AGENT_BASIS_INVALID'):r.agent_tools.media.basis(pid,h['run']['runId'],{**args,'basisRef':wrong['basisRef']})


@pytest.mark.parametrize('seconds,ticks',[(0,0),(.1,100000),(.000001,1),(1.234567,1234567)])
def test_seconds_convert_exactly(seconds,ticks):assert time_ticks(seconds)==ticks


def test_excess_time_precision_does_not_silently_round():
    with pytest.raises(ContractError,match='EDIT_TIME_PRECISION'):time_ticks(.0000001)


def test_real_frame_context_contains_actual_tail_without_full_index(runtime,tmp_path):
    r=runtime;pid=r.projects.create('实际帧依据')['id'];path=tmp_path/'source.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=96x64:r=10:d=2','-c:v','libx264','-threads','1',str(path)],check=True,capture_output=True)
    n=imported(r,pid,'video',path.read_bytes(),'source.mp4');h=agent(r,pid);before=deepcopy(r.projects.read(pid));out=context(h,n['id'])
    assert out['data']['firstFrameSeconds']==0 and out['data']['lastFrameSeconds']==1.9 and 'positions' not in out['data']
    basis=r.agent_tools.media.basis(pid,h['run']['runId'],dict(nodeId=n['id'],basisRef=out['basisRef'],operation=dict(key='video.extract_frames',frames=['last',0,'last'])))['snapshot']
    op=normalize(basis['context'],basis['frameBounds'],dict(key='video.extract_frames',frames=['last',0,'last']))
    assert op['positions']==[1900000,0,1900000] and r.projects.read(pid)==before


def test_unready_and_locked_sources_have_no_write_basis(runtime):
    r=runtime;pid=r.projects.create('不可编辑来源')['id'];h=agent(r,pid);empty=create(r,pid,'image')
    assert context(h,empty['id'])['basisRef'] is None
    n=imported(r,pid,'image',png(),'source.png');current=next(x for x in r.projects.read(pid)['nodes'] if x['id']==n['id'])
    r.commands.submit(request(pid,'node.set_lock',dict(nodeId=n['id'],locked=True),[version(current)]))
    out=context(h,n['id']);assert out['basisRef'] is None and out['data']['operations'][0]['reason']=='NODE_LOCKED'


def edit(h,nid,operation,**options):
    base=context(h,nid)
    return ok(h,'media_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=operation,**options))


@pytest.mark.parametrize('suffix,codec,mime',[('png','png','image/png'),('jpg','mjpeg','image/jpeg'),('webp','libwebp','image/webp')])
def test_agent_image_transforms_keep_format_material_role_original_and_replay(runtime,tmp_path,suffix,codec,mime):
    r=runtime;pid=r.projects.create('Agent 图片编辑')['id'];path=tmp_path/('source.'+suffix)
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=120x80','-frames:v','1','-threads','1','-c:v',codec,str(path)],check=True,capture_output=True)
    n=imported(r,pid,'image',path.read_bytes(),path.name);h=agent(r,pid);before=deepcopy(r.projects.read(pid));r.jobs.start()
    out=edit(h,n['id'],dict(key='image.transform',rotation=90,flipHorizontal=True,aspectRatio='1:1'))
    assert out['data']['waitResult']['outcome']=='completed' and not out['data']['noChange'],out
    assert out['data']['operation']['rectangle']==dict(x=0,y=20,width=80,height=80)
    state=r.projects.read(pid);assert len(state['jobs'])==1 and len(state['assets'])==2 and len(state['resultVersions'])==2
    node=next(x for x in state['nodes'] if x['id']==n['id']);assert node['binding']['role']=='material' and node['currentResultVersionId']==out['location']['resultVersionId']
    asset=next(a for a in state['assets'] if a['id']==out['location']['assetId']);assert asset['metadata']['width']==asset['metadata']['height']==80 and asset['metadata']['mimeType']==mime
    assert before['assets'][0] in state['assets']
    from .test_agent_tools import records
    call=records(h,'tool_call')[-1];assert r.agent_tools.execute(pid,h['run']['runId'],call['id'])==out and r.projects.read(pid)==state


def test_noop_image_has_formal_unchanged_receipt_without_job_wait_or_artifacts(runtime):
    r=runtime;pid=r.projects.create('无变化')['id'];n=imported(r,pid,'image',png(120,80),'source.png');h=agent(r,pid);before=deepcopy(r.projects.read(pid));r.jobs.start()
    out=edit(h,n['id'],dict(key='image.transform'))
    assert out['data']['noChange'] and not out['data']['submitted'] and out['data']['jobId'] is None
    assert out['data']['waitResult'] is None and out['data']['outputs']==[] and out['location'] is None
    state=r.projects.read(pid);assert state['assets']==before['assets'] and state['nodes']==before['nodes'] and not state['jobs']
    from .test_agent_tools import records
    assert not records(h,'job_link') and not records(h,'job_wait')
    link=records(h,'operation_link')[0];assert link['receipt']['outcome']=='applied' and not link['receipt']['changes']


def test_stale_edit_basis_and_out_of_bounds_crop_never_modify_source(runtime):
    r=runtime;pid=r.projects.create('编辑拒绝')['id'];n=imported(r,pid,'image',png(120,80),'source.png');h=agent(r,pid);base=context(h,n['id']);before=deepcopy(r.projects.read(pid))
    bad=invoke(h,'media_edit',dict(nodeId=n['id'],basisRef=base['basisRef'],operation=dict(key='image.transform',rectangle=dict(x=100,y=0,width=30,height=80))))
    assert bad['error']['code']=='CROP_OUT_OF_BOUNDS' and r.projects.read(pid)==before
    node=next(x for x in before['nodes'] if x['id']==n['id']);r.commands.submit(request(pid,'node.rename',dict(nodeId=n['id'],title='用户改名'),[version(node)]))
    stale=invoke(h,'media_edit',dict(nodeId=n['id'],basisRef=base['basisRef'],operation=dict(key='image.transform',flipVertical=True)))
    assert stale['status']=='rejected' and stale['error']['code']=='VERSION_CONFLICT',stale
    assert not r.projects.read(pid)['jobs']


def av_source(r,pid,tmp_path,kind,suffix='wav',codec='pcm_s24le'):
    path=tmp_path/('source.'+('mp4' if kind=='video' else suffix))
    cmd=['ffmpeg','-v','error','-f','lavfi','-i']
    if kind=='video':cmd+=['testsrc2=s=96x64:r=10:d=3','-f','lavfi','-i','sine=frequency=500:sample_rate=22050:duration=3','-c:v','libx264','-c:a','aac','-pix_fmt','yuv420p','-threads','1']
    else:cmd+=['sine=frequency=500:sample_rate=22050:duration=3','-c:a',codec,'-threads','1']
    subprocess.run([*cmd,str(path)],check=True,capture_output=True)
    return imported(r,pid,kind,path.read_bytes(),path.name)


def test_agent_video_trim_reports_actual_frame_boundaries_and_keeps_sound(runtime,tmp_path):
    r=runtime;pid=r.projects.create('视频裁剪')['id'];n=av_source(r,pid,tmp_path,'video');h=agent(r,pid);r.jobs.start();before=deepcopy(r.projects.read(pid))
    out=edit(h,n['id'],dict(key='media.trim',startSeconds=.15,endSeconds=1.65))
    assert out['data']['waitResult']['outcome']=='completed',out
    assert out['data']['operation']['sourceIn']==100000 and out['data']['operation']['sourceOut']==1600000
    state=r.projects.read(pid);asset=next(a for a in state['assets'] if a['id']==out['location']['assetId']);m=asset['metadata']
    assert m['mimeType']=='video/mp4' and m['hasAudio'] and abs(m['duration']['ticks']/m['duration']['ticksPerSecond']-1.5)<.1
    assert before['assets'][0] in state['assets'] and len(state['resultVersions'])==2
    assert state['generationSpecs']==before['generationSpecs']


@pytest.mark.parametrize('suffix,codec,mime',[('wav','pcm_s24le','audio/wav'),('mp3','libmp3lame','audio/mpeg'),('flac','flac','audio/flac'),('ogg','libvorbis','audio/ogg')])
def test_agent_audio_trim_keeps_format_sample_rate_and_original(runtime,tmp_path,suffix,codec,mime):
    r=runtime;pid=r.projects.create('音频裁剪')['id'];n=av_source(r,pid,tmp_path,'audio',suffix,codec);h=agent(r,pid);r.jobs.start();before=deepcopy(r.projects.read(pid))
    out=edit(h,n['id'],dict(key='media.trim',startSeconds=.25,endSeconds=1.75))
    assert out['data']['waitResult']['outcome']=='completed',out
    state=r.projects.read(pid);asset=next(a for a in state['assets'] if a['id']==out['location']['assetId']);m=asset['metadata']
    assert m['mimeType']==mime and m['sampleRate']==22050 and m['channels']==1
    assert abs(m['duration']['ticks']/m['duration']['ticksPerSecond']-1.5)<.1
    assert before['assets'][0] in state['assets'] and len(state['resultVersions'])==2


def test_invalid_trim_does_not_clamp_extend_or_create_jobs(runtime,tmp_path):
    r=runtime;pid=r.projects.create('非法区间')['id'];n=av_source(r,pid,tmp_path,'audio');h=agent(r,pid);base=context(h,n['id']);before=deepcopy(r.projects.read(pid))
    for start,end,code in [(0,.99,'EDIT_TOO_SHORT'),(2,4,'SOURCE_OUT_OF_BOUNDS'),(2,1,'SOURCE_OUT_OF_BOUNDS'),(.0000001,2,'EDIT_TIME_PRECISION')]:
        out=invoke(h,'media_edit',dict(nodeId=n['id'],basisRef=base['basisRef'],operation=dict(key='media.trim',startSeconds=start,endSeconds=end)))
        assert out['error']['code']==code,out
    assert r.projects.read(pid)==before


def test_frame_batch_returns_all_new_nodes_in_requested_order_and_counts_adoption(runtime,tmp_path):
    r=runtime;pid=r.projects.create('取帧多成果')['id'];n=av_source(r,pid,tmp_path,'video');h=agent(r,pid);r.jobs.start()
    source=next(x for x in r.projects.read(pid)['nodes'] if x['id']==n['id']);source_result=source['currentResultVersionId']
    out=edit(h,n['id'],dict(key='video.extract_frames',frames=['last',0,'last']))
    assert out['data']['waitResult']['outcome']=='completed' and out['location'] is None,out
    outputs=out['data']['outputs'];assert len(outputs)==3 and len({o['nodeId'] for o in outputs})==3
    assert [o['title'] for o in outputs]==['图片 1','图片 2','图片 3']
    assert all(o['created'] and o['currentlyAdopted'] for o in outputs)
    state=r.projects.read(pid);assert next(x for x in state['nodes'] if x['id']==n['id'])['currentResultVersionId']==source_result
    images={x['id']:x for x in state['nodes'] if x['kind']=='image'}
    assert all(images[o['nodeId']]['binding']['role']=='material' for o in outputs)
    assets={a['id']:a for a in state['assets']};assert all(assets[o['assetId']]['metadata']['mimeType']=='image/png' for o in outputs)
    assert assets[outputs[0]['assetId']]['fingerprint']==assets[outputs[2]['assetId']]['fingerprint']
    task=out['data']['waitResult']['tasks'][0];assert task['currentOutputAdoptedCount']==3 and task['currentOutputAdopted']
    assert [o['nodeId'] for o in task['outputs']]==[o['nodeId'] for o in outputs]
    # Adopting another version on an output owner changes current adoption,
    # even though the original source video selection remains unchanged.
    from .test_node_content import current
    from io import BytesIO
    one=current(r,pid,outputs[0]['nodeId']);upload=r.assets.upload(pid,'image',BytesIO(png(48,48)))
    result=r.commands.submit(request(pid,'node.import_file',dict(nodeId=one['id'],importToken=upload['importToken'],name='replacement.png',incomingPolicy='reject',impactFingerprint=None),[version(one)]))
    assert result['outcome']=='applied',result
    observed=r.agent_tools.tasks.views(pid,[out['data']['jobId']])[0][0]
    assert observed['currentOutputAdoptedCount']==2 and sum(o['currentlyAdopted'] for o in observed['outputs'])==2
    from .test_agent_tools import records
    call=records(h,'tool_call')[-1];assert r.agent_tools.execute(pid,h['run']['runId'],call['id'])==out


def test_frame_count_empty_end_and_invalid_types_never_create_job(runtime,tmp_path):
    r=runtime;pid=r.projects.create('取帧拒绝')['id'];n=av_source(r,pid,tmp_path,'video');h=agent(r,pid);base=context(h,n['id']);before=deepcopy(r.projects.read(pid))
    for frames in [[],[0]*6,['current'],[3]]:
        out=invoke(h,'media_edit',dict(nodeId=n['id'],basisRef=base['basisRef'],operation=dict(key='video.extract_frames',frames=frames)))
        assert out['status'] in {'rejected','failed'},out
    assert r.projects.read(pid)==before


def test_five_frames_keep_original_order_and_repeated_endpoints(runtime,tmp_path):
    r=runtime;pid=r.projects.create('五帧上限')['id'];n=av_source(r,pid,tmp_path,'video');h=agent(r,pid);r.jobs.start()
    out=edit(h,n['id'],dict(key='video.extract_frames',frames=[1,'last',0,'first',1]))
    assert out['data']['waitResult']['outcome']=='completed' and len(out['data']['outputs'])==5,out
    assert out['data']['operation']['positions']==[1000000,2900000,0,0,1000000]


def test_edit_conflict_keeps_original_selection_and_retains_formal_output(runtime):
    from dataclasses import replace
    from threading import Event
    from concurrent.futures import ThreadPoolExecutor
    from .test_node_content import current
    r=runtime;pid=r.projects.create('条件采用')['id'];n=imported(r,pid,'image',png(120,80),'source.png');h=agent(r,pid);entered,release=Event(),Event();profile=r.jobs.executors._profiles['local.media']
    def held(ctx):profile.execute(ctx);entered.set();assert release.wait(15)
    r.jobs.executors._profiles['local.media']=replace(profile,execute=held);r.jobs.start()
    try:
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(edit,h,n['id'],dict(key='image.transform',flipHorizontal=True));assert entered.wait(12)
            selected=current(r,pid,n['id']);source_version=selected['currentResultVersionId']
            r.commands.submit(request(pid,'node.set_lock',dict(nodeId=n['id'],locked=True),[version(selected)]));release.set();out=future.result(timeout=12)
        assert out['data']['waitResult']['outcome']=='completed' and not out['data']['outputs'][0]['currentlyAdopted']
        assert current(r,pid,n['id'])['currentResultVersionId']==source_version and len(r.projects.read(pid)['assets'])==2
    finally:release.set()


def test_submit_only_and_explicit_cancel_keep_original_without_new_outputs(runtime):
    r=runtime;pid=r.projects.create('明确取消编辑')['id'];n=imported(r,pid,'image',png(120,80),'source.png');h=agent(r,pid)
    out=edit(h,n['id'],dict(key='image.transform',flipHorizontal=True),wait=False)
    assert out['data']['waitResult'] is None and not out['data']['outputs']
    observed=ok(h,'job_get',dict(jobId=out['data']['jobId']))
    cancelled=ok(h,'job_cancel',dict(jobId=out['data']['jobId'],basisRef=observed['basisRef']))
    assert cancelled['data']['task']['status']=='cancelled' and len(r.projects.read(pid)['assets'])==1
    from .test_agent_tools import records
    assert not records(h,'job_wait')


def test_partial_frame_interruption_resumes_original_job_without_partial_or_duplicate_nodes(runtime,tmp_path):
    from opendirector_backend.modules.jobs.executors import ExecutionInterrupted
    r=runtime;pid=r.projects.create('原取帧任务恢复')['id'];n=av_source(r,pid,tmp_path,'video');h=agent(r,pid);r.jobs.start();original=r.jobs.output;seen=[]
    def interrupted(ctx,index,kind,source,**kwargs):
        result=original(ctx,index,kind,source,**kwargs)
        if not seen:seen.append(True);raise ExecutionInterrupted()
        return result
    r.jobs.output=interrupted
    out=edit(h,n['id'],dict(key='video.extract_frames',frames=['last',0,'last']))
    assert out['data']['waitResult']['outcome']=='attention' and len(r.projects.read(pid)['nodes'])==1
    assert out['data']['waitResult']['tasks'][0]['status']=='interrupted',out['data']['waitResult']['tasks'][0]['error']
    jid=out['data']['jobId'];observation=ok(h,'job_get',dict(jobId=jid));ok(h,'job_resume',dict(jobId=jid,basisRef=observation['basisRef']))
    resumed=ok(h,'await_jobs',dict(jobIds=[jid]));assert resumed['data']['outcome']=='completed'
    state=r.projects.read(pid);assert len(state['jobs'])==1 and len(state['nodes'])==len(state['assets'])==4
    assert len({o['nodeId'] for o in resumed['data']['tasks'][0]['outputs']})==3


def test_generation_role_and_configuration_survive_edit_and_extracted_frames(runtime,mp4):
    from .test_agent_generation_media import configured,submit
    from .test_video_generation import configure,transport
    r=runtime;configure(r);pid=r.projects.create('生成节点编辑')['id'];h=agent(r,pid);r.jobs.start();calls=[];transport(r,mp4,calls)
    nid=configured(h,'video','生成参考视频');submit(h,nid);before=deepcopy(r.projects.read(pid))
    out=edit(h,nid,dict(key='video.extract_frames',frames=['first','last']))
    assert out['data']['waitResult']['outcome']=='completed',out
    state=r.projects.read(pid);derived=[n for n in state['nodes'] if n['kind']=='image']
    assert len(derived)==2 and all(n['binding']['role']=='generation' for n in derived)
    source=next(n for n in state['nodes'] if n['id']==nid);assert source['currentResultVersionId']==before['nodes'][0]['currentResultVersionId']
    assert all(s in state['generationSpecs'] for s in before['generationSpecs'])
    # Same-kind editing also keeps the original generation configuration.
    cropped=edit(h,derived[0]['id'],dict(key='image.transform',aspectRatio='16:9'))
    assert cropped['data']['waitResult']['outcome']=='completed'
    final=next(n for n in r.projects.read(pid)['nodes'] if n['id']==derived[0]['id']);assert final['binding']==derived[0]['binding']


def fixed_agent(r,pid,nid):
    from uuid import uuid4
    s=r.assistant;node=next(n for n in r.projects.read(pid)['nodes'] if n['id']==nid);version=next(v for v in r.projects.read(pid)['resultVersions'] if v['id']==node['currentResultVersionId']);binding=r.agent_tools.registry.binding();sid=s.create_session(pid)
    snapshot=dict(scope='input_reference',nodeId=nid,title=node['title'],kind=node['kind'],resultVersionId=version['id'],assetId=version['asset']['assetId'],fingerprint=version['asset']['fingerprint'],selectionRevision=node['selectionRevision'],contentAccess='node_facts')
    run=s.accept(dict(contractVersion=1,projectId=pid,sessionId=sid['sessionId'],requestId=str(uuid4()),text='编辑明确引用的图片。',references=[dict(nodeId=nid,resultVersionId=None)],previousRunId=None),
        model=dict(modelId=str(uuid4()),connectionId=str(uuid4()),modelRevision=1,providerId='deepseek',modelName='controlled'),tool_catalog=binding,authorization=dict(mode='write',toolNames=binding['toolNames']),reference_snapshots=[snapshot])
    run=s.transition(pid,run['runId'],'running',expected_revision=run['revision'])
    return dict(r=r,pid=pid,s=s,session=sid,run=run,bridge=r.agent_tools)


def test_fixed_chat_reference_cannot_drift_but_own_sequential_edits_can_continue(runtime):
    from .test_node_content import current
    from io import BytesIO
    r=runtime;pid=r.projects.create('固定输入引用')['id'];n=imported(r,pid,'image',png(120,80),'source.png');h=fixed_agent(r,pid,n['id']);r.jobs.start()
    edit(h,n['id'],dict(key='image.transform',flipHorizontal=True));edit(h,n['id'],dict(key='image.transform',flipVertical=True))
    assert len(r.projects.read(pid)['jobs'])==2
    selected=current(r,pid,n['id']);upload=r.assets.upload(pid,'image',BytesIO(png(64,64)))
    r.commands.submit(request(pid,'node.import_file',dict(nodeId=n['id'],importToken=upload['importToken'],name='external.png',incomingPolicy='reject',impactFingerprint=None),[version(selected)]))
    out=invoke(h,'media_edit_context',dict(nodeId=n['id']));assert out['error']['code']=='AGENT_REFERENCE_CHANGED',out
    assert len(r.projects.read(pid)['jobs'])==2


def test_lost_noop_receipt_recovers_unchanged_result_without_job_or_second_command(runtime,monkeypatch):
    from opendirector_backend.modules.assistant.recovery import Reconciler
    from .test_agent_tools import records
    r=runtime;pid=r.projects.create('无变化回执恢复')['id'];n=imported(r,pid,'image',png(120,80),'source.png');h=agent(r,pid);base=context(h,n['id']);original=r.commands.submit;sent=[]
    def lost(command,**kwargs):
        sent.append(command['operationId']);original(command,**kwargs);raise OSError('lost noop receipt')
    monkeypatch.setattr(r.commands,'submit',lost)
    out=invoke(h,'media_edit',dict(nodeId=n['id'],basisRef=base['basisRef'],operation=dict(key='image.transform')))
    assert out['status']=='unknown';h['s'].interrupt_active()
    recovered=Reconciler(h['s'],h['bridge']).reconcile(pid,h['run']['runId']);assert recovered['recovery']['canResume'],recovered
    call=records(h,'tool_call')[-1];assert call['status']=='succeeded' and call['result']['data']['noChange']
    assert len(sent)==1 and not records(h,'job_link') and not r.projects.read(pid)['jobs']
