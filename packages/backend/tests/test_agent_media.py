"""Public mixed-media Agent inputs with real local files and controlled provider HTTP."""
import base64
from copy import deepcopy
from io import BytesIO
import json
import struct
from threading import Event
import time

import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.models.media_inputs import media_capabilities, accepts_media, MIB
from .test_agent_loop import h,uid,request,script,frames,call,wait,records,pytestmark
from .test_agent_context import history
from .test_agent_images import image_bytes
from .test_text_generation import configure,imported
from .test_video_generation import mp4,audio
from .test_node_content import png,request as command,version


def video_bytes(body):
    return [base64.b64decode(b['video_url']['url'].split(',',1)[1]) for m in body['messages']
            if isinstance(m.get('content'),list) for b in m['content'] if b['type']=='video_url']


def video_request(h,mp4,*,provider='minimax',name='MiniMax-M3.1-Flash',mixed=False):
    r=h['r'];node=imported(r,h['pid'],'video',mp4,'reference.mp4');model=configure(r,provider,name)
    value=request(h,'请分析参考视频的画面，只在对话回答，不分析音轨。','read');value['modelId']=model['id']
    value['input']['references']=[dict(nodeId=node['id'],resultVersionId=None)]
    if mixed:
        image=imported(r,h['pid'],'image',png(),'image.png');sound=imported(r,h['pid'],'audio',audio(),'sound.wav')
        value['input']['references'] += [dict(nodeId=n['id'],resultVersionId=None) for n in [image,sound]]
    return value,node


@pytest.mark.parametrize('provider,name,video_status,adapter',[('minimax','MiniMax-M3.1-Flash','verified',True),
    ('minimax','MiniMax-M4','verified',True),('minimax','MiniMax-M3','verified',True),('minimax','alias','unknown',True),
    ('deepseek','deepseek-flash','unsupported',False),('deepseek','alias','unsupported',False)])
def test_capabilities_separate_model_declaration_and_implemented_transport(h,provider,name,video_status,adapter):
    r=h['r'];model=configure(r,provider,name);config=r.models.config(model['id'])
    caps=next(m for m in r.models.listing()['models'] if m['id']==model['id'])['capabilities']['mediaInputs']
    assert caps==media_capabilities(config)
    assert caps['video']['status']==video_status and caps['video']['adapter']==adapter
    assert caps['audio']['adapter'] is False and caps['audio']['status']=='unsupported'
    assert accepts_media(config,'audio') is False
    if name=='alias':assert caps['audio']['model']=='unknown'
    else:assert caps['audio']['model']=='unsupported'


@pytest.mark.parametrize('mixed',[False,True])
def test_actual_video_and_mixed_media_share_pinned_messages_and_compact_records(h,mp4,mixed):
    value,node=video_request(h,mp4,mixed=mixed)
    seen=script(h,lambda *_:frames({'content':'已分析视频画面；音频参考仅提供节点属性。'}))
    run=h['r'].agent_engine.submit(value)['run'];out=wait(h,run);assert out['status']=='succeeded',out
    assert len(seen)==1 and video_bytes(seen[0])==[mp4]
    assert image_bytes(seen[0])==([png()] if mixed else [])
    evidence=records(h,run,'read_basis');assert evidence[0]['snapshot']['contentAccess']=='video'
    assert evidence[0]['snapshot']['metadata']['mimeType']=='video/mp4'
    if mixed:assert evidence[2]['snapshot']['contentAccess']=='node_facts'
    step=records(h,run,'model_step')[0]
    assert len(step['request']['mediaInputs'])==(2 if mixed else 1)
    assert 'base64,' not in json.dumps(step) and not records(h,run,'operation_link')
    assert 'contentAccess=video 只支持画面理解' in seen[0]['messages'][0]['content'] and '不能声称听懂声音' in seen[0]['messages'][0]['content']


@pytest.mark.parametrize('provider,name,expected',[('deepseek','deepseek-flash',False),('minimax','alias',True)])
def test_unsupported_and_unknown_video_capabilities_have_different_delivery(h,mp4,provider,name,expected):
    value,node=video_request(h,mp4,provider=provider,name=name)
    seen=script(h,lambda *_:frames({'content':'参考信息已读取。'}));run=h['r'].agent_engine.submit(value)['run']
    assert wait(h,run)['status']=='succeeded'
    assert video_bytes(seen[0])==([mp4] if expected else [])
    assert records(h,run,'read_basis')[0]['snapshot']['contentAccess']==('video' if expected else 'node_facts')


def test_unknown_audio_model_declaration_does_not_activate_unimplemented_audio_transport(h,mp4,monkeypatch):
    value,node=video_request(h,mp4,mixed=True)
    r=h['r'];config=r.models.config(value['modelId'])
    # A discovered audio claim still cannot authorize an absent wire handler.
    config['discoveredInputKinds']=['text','image','video','audio']
    original=r.models.config;monkeypatch.setattr(r.models,'config',lambda mid:deepcopy(config) if mid==value['modelId'] else original(mid))
    assert media_capabilities(config)['audio']==dict(model='verified',adapter=False,status='unsupported',scope='none')
    seen=script(h,lambda *_:frames({'content':'音频仅引用节点属性。'}));run=r.agent_engine.submit(value)['run']
    assert wait(h,run)['status']=='succeeded'
    assert [v for v in records(h,run,'read_basis') if v['snapshot'].get('scope')=='input_reference'][-1]['snapshot']['contentAccess']=='node_facts'
    assert not any(b['type'] in {'audio_url','input_audio'} for m in seen[0]['messages'] if isinstance(m.get('content'),list) for b in m['content'])


def test_provider_rejection_preserves_video_input_and_never_retries_without_it(h,mp4):
    value,_=video_request(h,mp4,name='alias')
    seen=script(h,lambda *_:httpx.Response(400,json={'error':{'message':'video input is unavailable for this model'}}))
    run=h['r'].agent_engine.submit(value)['run'];out=wait(h,run)
    assert out['status']=='failed' and len(seen)==1 and video_bytes(seen[0])==[mp4]
    assert 'video input is unavailable' in records(h,run,'model_step')[0]['error']['message']
    assert out['input']==value['input'] and not records(h,run,'operation_link')


def test_switching_to_image_only_model_cannot_drop_video_from_mixed_history(h,mp4):
    value,_=video_request(h,mp4,mixed=True);r=h['r']
    script(h,lambda *_:frames({'content':'初次视频画面分析完成。'}));run=r.agent_engine.submit(value)['run']
    assert wait(h,run)['status']=='succeeded'
    model=configure(r,'deepseek','deepseek-flash');follow=request(h,'继续分析原视频。','read');follow['modelId']=model['id']
    seen=script(h,lambda *_:pytest.fail('cannot drop video to make the request valid'))
    later=r.agent_engine.submit(follow)['run'];out=wait(h,later)
    assert out['status']=='failed' and out['stopReason']=='MODEL_INPUT_UNSUPPORTED' and not seen


def test_video_reference_version_stays_fixed_during_tools_followup_and_compaction(h,mp4,monkeypatch):
    # Force the intended compaction boundary with a fixture budget, just as the
    # image case does. Production uses the model-aware 128K-token budget.
    from opendirector_backend.modules.assistant.context import ContextAssembler
    original_init=ContextAssembler.__init__
    def tight(self,*args,**kwargs):
        kwargs.setdefault('byte_limit',48*1024)
        original_init(self,*args,**kwargs)
    monkeypatch.setattr(ContextAssembler,'__init__',tight)
    value,node=video_request(h,mp4,mixed=True);r=h['r'];original=node['id']
    old=r.agent_tools.reads.node_context(h['pid'],original)[2]['id']
    def respond(body,n):
        assert video_bytes(body)==[mp4] and image_bytes(body)==[png()]
        if n==1:
            current=r.agent_tools.reads.node_context(h['pid'],original)[1]
            changed=mp4+struct.pack('!I4s',16,b'free')+b'new-copy'
            upload=r.assets.upload(h['pid'],'video',BytesIO(changed))
            receipt=r.commands.submit(command(h['pid'],'node.import_file',dict(nodeId=original,importToken=upload['importToken'],
                name='new-version.mp4',incomingPolicy='reject',impactFingerprint=None),[version(current)]))
            assert receipt['outcome']=='applied'
            return call('node_history',dict(nodeId=original,resultVersionId=old,mode='detail'))
        return frames({'content':'按最初固定的视频画面回答。'})
    seen=script(h,respond);run=r.agent_engine.submit(value)['run'];assert wait(h,run)['status']=='succeeded'
    assert len(seen)==2 and records(h,run,'read_basis')[0]['snapshot']['resultVersionId']==old
    history(h,n=3)
    def summarized(body,n):
        if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']:
            assert not video_bytes(body) and not image_bytes(body)
            return frames({'content':'之前分析固定视频与图片的画面，音频仅有属性。'})
        assert video_bytes(body)==[mp4] and image_bytes(body)==[png()]
        return frames({'content':'继续依据原视频画面。'})
    later=script(h,summarized);follow=request(h,'继续分析原视频画面。','read');follow['modelId']=value['modelId']
    next_run=r.agent_engine.submit(follow)['run'];assert wait(h,next_run)['status']=='succeeded'
    assert len(later)==2 and records(h,next_run,'context_checkpoint')
    assert {d['runId'] for d in records(h,next_run,'model_step')[-1]['request']['mediaInputs']}=={run['runId']}


def test_mixed_video_input_resume_keeps_original_asset_and_write_identity(h,mp4,monkeypatch):
    value,node=video_request(h,mp4,mixed=True);value['mode']='write';r=h['r'];submit=r.commands.submit
    def lost(*a,**k):submit(*a,**k);raise ConnectionError('lost receipt')
    with monkeypatch.context() as m:
        m.setattr(r.commands,'submit',lost);seen=script(h,lambda *_:call('node_create',dict(kind='text',title='视频分析')))
        run=r.agent_engine.submit(value)['run'];assert wait(h,run)['status']=='interrupted'
    end=time.monotonic()+5
    while r.agent_engine.has_pending(h['pid']) and time.monotonic()<end:time.sleep(.01)
    restored=script(h,lambda *_:frames({'content':'已核对原节点并依据原视频完成。'}))
    r.agent_engine.resume(dict(contractVersion=1,projectId=h['pid'],runId=run['runId'],requestId=uid()))
    assert wait(h,run)['status']=='succeeded'
    assert video_bytes(seen[0])==video_bytes(restored[0])==[mp4]
    assert image_bytes(restored[0])==[png()] and len(records(h,run,'operation_link'))==1


def test_stop_during_video_preparation_prevents_network_request(h,mp4,monkeypatch):
    from opendirector_backend.modules.assistant import media
    value,_=video_request(h,mp4);original=media.read_content;entered=Event();release=Event();count=0
    def pause(*args):
        nonlocal count
        count+=1
        if count>1:entered.set();assert release.wait(8)
        return original(*args)
    monkeypatch.setattr(media,'read_content',pause)
    seen=script(h,lambda *_:pytest.fail('stopped preparation must not submit'))
    run=h['r'].agent_engine.submit(value)['run'];assert entered.wait(8)
    try:
        h['r'].agent_engine.stop(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']))
        assert wait(h,run)['status']=='stopped' and not seen
    finally:release.set()


@pytest.mark.parametrize('problem',['deleted','missing','format','size','combined'])
def test_invalid_explicit_video_is_rejected_before_acceptance(h,mp4,monkeypatch,problem):
    from opendirector_backend.modules.assistant import media
    value,node=video_request(h,mp4,mixed=problem=='combined');r=h['r']
    entry=r.agent_tools.reads.asset_entry
    if problem=='missing':
        monkeypatch.setattr(media,'read_content',lambda *_:(_ for _ in ()).throw(ContractError('ASSET_FILE_MISSING','素材文件缺失。')))
    else:
        context=r.agent_tools.reads.node_context
        def broken(*args):
            state,n,result,asset=context(*args)
            if asset['kind']=='video':
                asset=deepcopy(asset)
                if problem=='format':asset['metadata']['mimeType']='video/webm'
                if problem in {'size','combined'}:asset['metadata']['sizeBytes']=51*MIB if problem=='size' else 44*MIB
            elif problem=='combined':
                asset=deepcopy(asset);asset['metadata']['sizeBytes']=8*MIB
            return state,n,result,asset
        monkeypatch.setattr(r.agent_tools.reads,'node_context',broken)
        if problem=='deleted':
            def deleted(*_):raise ContractError('ASSET_DELETED','素材已删除。')
            monkeypatch.setattr(r.agent_tools.reads,'asset_entry',deleted)
    seen=script(h,lambda *_:pytest.fail('invalid reference cannot submit'))
    with pytest.raises(ContractError):r.agent_engine.submit(value)
    with r.assistant.store.transaction() as db:assert db.execute('SELECT COUNT(*) FROM runs').fetchone()[0]==0
    assert not seen
