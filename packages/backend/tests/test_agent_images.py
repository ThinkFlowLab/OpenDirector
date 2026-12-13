"""Actual Agent loop and transport image blocks, pinned assets and recovery."""
import base64
from io import BytesIO
import json
from threading import Event
import time

import httpx
import pytest
from opendirector_contracts import ContractError
from .test_agent_loop import h, uid, request, script, frames, call, wait, records, pytestmark
from .test_text_generation import configure, imported
from .test_node_content import png, request as command, version


def image_request(h, *, name='deepseek-flash', provider='deepseek', raw=None):
    raw=png() if raw is None else raw
    node=imported(h['r'],h['pid'],'image',raw,'original.png')
    model=configure(h['r'],provider,name)
    value=request(h,'请描述参考图片，先只在对话中回答。','read')
    value['modelId']=model['id'];value['input']['references']=[dict(nodeId=node['id'],resultVersionId=None)]
    return value,node,raw


def image_bytes(body):
    return [base64.b64decode(b['image_url']['url'].split(',',1)[1]) for m in body['messages']
            if isinstance(m.get('content'),list) for b in m['content'] if b['type']=='image_url']


def replace(h,nid,raw):
    r=h['r'];node=next(n for n in r.projects.read(h['pid'])['nodes'] if n['id']==nid)
    upload=r.assets.upload(h['pid'],'image',BytesIO(raw))
    receipt=r.commands.submit(command(h['pid'],'node.import_file',dict(nodeId=nid,importToken=upload['importToken'],
        name='replacement.png',incomingPolicy='reject',impactFingerprint=None),[version(node)]))
    assert receipt['outcome']=='applied',receipt


@pytest.mark.parametrize('provider,name,capability',[('deepseek','deepseek-flash','verified'),
    ('minimax','MiniMax-M4','verified'),('minimax','MiniMax-M3.1-Flash','verified'),('deepseek','unknown-alias','unknown')])
def test_images_reach_actual_chat_completion_with_tools_and_compact_ledger(h,provider,name,capability):
    value,node,raw=image_request(h,name=name,provider=provider)
    seen=script(h,lambda *_:frames({'content':'图中包含彩色画面。'}))
    run=h['r'].agent_engine.submit(value)['run'];out=wait(h,run)
    assert out['status']=='succeeded',out
    assert len(seen)==1 and image_bytes(seen[0])==[raw]
    offered={tool['function']['name'] for tool in seen[0]['tools']}
    assert offered==set(run['authorization']['toolNames'])
    assert {'project_overview','node_read','motion_library_list','motion_library_get'}<=offered
    assert not offered&{'node_create','text_save','motion_library_add','motion_library_delete'}
    model=next(m for m in h['r'].models.listing()['models'] if m['id']==value['modelId'])
    assert model['capabilities']['mediaInputs']['image']['status']==capability
    evidence=records(h,run,'read_basis')[0]
    assert evidence['snapshot']['contentAccess']=='image' and evidence['snapshot']['metadata']['mimeType']=='image/png'
    step=records(h,run,'model_step')[0]
    assert step['request']['mediaInputs']==[dict(messageIndex=1,runId=run['runId'],readBasisId=evidence['id'])]
    assert 'base64,' not in json.dumps(step) and 'image_url' not in json.dumps(step)
    assert not records(h,run,'operation_link')


def test_fixed_image_survives_current_version_change_next_model_and_followup(h):
    value,node,raw=image_request(h)
    original=h['r'].projects.read(h['pid'])['nodes'][0]['currentResultVersionId']
    def respond(body,n):
        assert image_bytes(body)==[raw]
        if n==1:
            replace(h,node['id'],png(40,20))
            return call('node_history',dict(nodeId=node['id'],mode='detail',resultVersionId=original))
        return frames({'content':'按最初引用的图片回答。'})
    seen=script(h,respond);run=h['r'].agent_engine.submit(value)['run']
    assert wait(h,run)['status']=='succeeded' and len(seen)==2
    follow=request(h,'继续讨论原图。','read');follow['modelId']=value['modelId']
    next_run=h['r'].agent_engine.submit(follow)['run'];assert wait(h,next_run)['status']=='succeeded'
    assert image_bytes(seen[-1])==[raw] and len(seen)==3


def test_image_based_writing_keeps_image_in_every_step_and_saves_formal_text(h):
    value,source,raw=image_request(h);value['mode']='write'
    value['input']['text']='根据参考图写一段简短的创作描述，保存到画布。'
    def respond(body,n):
        assert image_bytes(body)==[raw]
        if n==1:return call('node_create',dict(kind='text',title='图片创作描述'))
        if n==2:
            result=json.loads(body['messages'][-1]['content'])
            return call('text_save',dict(nodeId=result['location']['nodeId'],basisRef=result['basisRef'],text='画面中的色彩形成平静的构图。'))
        return frames({'content':'描述已保存到画布。'})
    seen=script(h,respond);run=h['r'].agent_engine.submit(value)['run'];out=wait(h,run)
    assert out['status']=='succeeded' and len(seen)==3 and out['usage']['jobs']==0
    state=h['r'].projects.read(h['pid']);assert len(state['nodes'])==len(state['assets'])==len(state['resultVersions'])==2
    text=next(n for n in state['nodes'] if n['id']!=source['id'])
    _,_,_,asset=h['r'].agent_tools.reads.node_context(h['pid'],text['id'])
    assert h['r'].agent_tools.reads.text(h['pid'],asset)=='画面中的色彩形成平静的构图。'


def test_known_text_only_model_preserves_media_facts_without_pretending_to_see_image(h):
    value,node,_=image_request(h,name='deepseek-v4-pro')
    seen=script(h,lambda *_:frames({'content':'仅可读取图片节点属性，不能分析画面。'}))
    run=h['r'].agent_engine.submit(value)['run'];assert wait(h,run)['status']=='succeeded'
    assert not image_bytes(seen[0]) and 'node_facts' in seen[0]['messages'][1]['content']
    assert 'mediaInputs' not in records(h,run,'model_step')[0]['request']
    assert next(m for m in h['r'].models.listing()['models'] if m['id']==value['modelId'])['capabilities']['mediaInputs']['image']['status']=='unsupported'


def test_provider_image_rejection_is_not_retried_as_text_or_reclassified(h):
    value,_,raw=image_request(h,name='unknown-alias')
    seen=script(h,lambda *_:httpx.Response(400,json={'error':{'message':'image input not allowed for this model'}}))
    run=h['r'].agent_engine.submit(value)['run'];out=wait(h,run)
    assert out['status']=='failed' and len(seen)==1 and image_bytes(seen[0])==[raw]
    step=records(h,run,'model_step')[0]
    assert 'image input not allowed' in step['error']['message'] and not records(h,run,'operation_link')


def test_missing_explicit_image_fails_before_acceptance_without_changing_draft(h,monkeypatch):
    value,_,_=image_request(h);r=h['r']
    def missing(*_):raise ContractError('ASSET_FILE_MISSING','参考图片文件缺失。')
    monkeypatch.setattr(r.agent_tools.reads.assets,'open_content',missing)
    seen=script(h,lambda *_:pytest.fail('invalid image cannot reach provider'))
    with pytest.raises(ContractError,match='参考图片文件缺失'):r.agent_engine.submit(value)
    with r.assistant.store.transaction() as db:assert db.execute('SELECT COUNT(*) FROM runs').fetchone()[0]==0
    assert not seen


def test_image_content_larger_than_text_budget_uses_separate_transport_budget(h):
    from opendirector_backend.modules.assistant.context import ContextAssembler
    import struct,zlib,random
    def chunk(kind,data):return struct.pack('!I',len(data))+kind+data+struct.pack('!I',zlib.crc32(kind+data))
    width=160;pixels=random.Random(42).randbytes(width*width*3)
    raw=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',width,width,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b''.join(b'\0'+pixels[i:i+width*3] for i in range(0,len(pixels),width*3))))+chunk(b'IEND',b'')
    assert len(raw)>48*1024
    value,_,_=image_request(h,raw=raw)
    seen=script(h,lambda *_:frames({'content':'图片已读取。'}));run=h['r'].agent_engine.submit(value)['run']
    assert wait(h,run)['status']=='succeeded' and image_bytes(seen[0])==[raw]
    ContextAssembler(h['r'].assistant).check(records(h,run,'model_step')[0]['request']['messages'])


def test_resume_after_lost_tool_receipt_reuses_original_image(h,monkeypatch):
    value,node,raw=image_request(h);value['mode']='write';r=h['r']
    original=r.commands.submit
    def lost(*a,**k):original(*a,**k);raise ConnectionError('lost formal receipt')
    with monkeypatch.context() as m:
        m.setattr(r.commands,'submit',lost)
        seen=script(h,lambda *_:call('node_create',dict(kind='text',title='恢复边界测试')))
        run=r.agent_engine.submit(value)['run'];out=wait(h,run)
        assert out['status']=='interrupted',out
    replace(h,node['id'],png(22,22))
    end=time.monotonic()+5
    while r.agent_engine.has_pending(h['pid']) and time.monotonic()<end:time.sleep(.01)
    restored=script(h,lambda *_:frames({'content':'已核对原创建并继续依据原图回答。'}))
    r.agent_engine.resume(dict(contractVersion=1,projectId=h['pid'],runId=run['runId'],requestId=uid()))
    out=wait(h,run);assert out['status']=='succeeded',out
    assert image_bytes(seen[0])==image_bytes(restored[0])==[raw]
    assert len(records(h,run,'operation_link'))==1 and len(r.projects.read(h['pid'])['nodes'])==2


def test_stop_during_image_preparation_does_not_send_request(h,monkeypatch):
    from opendirector_backend.modules.assistant import media
    value,_,_=image_request(h);original=media.read_content;entered=Event();release=Event();count=0
    def paused(*a):
        nonlocal count
        count+=1
        if count>1:entered.set();assert release.wait(8)
        return original(*a)
    monkeypatch.setattr(media,'read_content',paused)
    seen=script(h,lambda *_:pytest.fail('stopped preparation cannot submit'))
    run=h['r'].agent_engine.submit(value)['run'];assert entered.wait(8)
    try:
        h['r'].agent_engine.stop(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']))
        assert wait(h,run)['status']=='stopped' and not seen
    finally:release.set()


def test_compaction_retains_original_image_after_old_input_is_summarized(h,monkeypatch):
    from .test_agent_context import history
    from opendirector_backend.modules.assistant.context import ContextAssembler
    original_init=ContextAssembler.__init__
    def tight(self,*args,**kwargs):
        kwargs.setdefault('byte_limit',48*1024);original_init(self,*args,**kwargs)
    monkeypatch.setattr(ContextAssembler,'__init__',tight)
    value,_,raw=image_request(h)
    script(h,lambda *_:frames({'content':'最初图片分析已完成。'}))
    initial=h['r'].agent_engine.submit(value)['run'];assert wait(h,initial)['status']=='succeeded'
    history(h,n=3)
    def respond(body,n):
        if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']:
            assert not image_bytes(body)
            return frames({'content':'先前只讨论参考图片，保留原约束。'})
        assert image_bytes(body)==[raw]
        return frames({'content':'继续依据最初的图片讨论。'})
    seen=script(h,respond);follow=request(h,'继续讨论原图，不修改画布。','read');follow['modelId']=value['modelId']
    run=h['r'].agent_engine.submit(follow)['run'];out=wait(h,run)
    assert out['status']=='succeeded' and len(seen)==2
    assert len(records(h,run,'context_checkpoint'))==1
    assert records(h,run,'model_step')[-1]['request']['mediaInputs'][0]['runId']==initial['runId']
    assert '图片分析' not in records(h,run,'model_step')[-1]['request']['messages'][1]['content']


def test_switch_to_text_only_model_does_not_drop_prior_image_silently(h):
    value,_,_=image_request(h)
    script(h,lambda *_:frames({'content':'已读取原图。'}));initial=h['r'].agent_engine.submit(value)['run']
    assert wait(h,initial)['status']=='succeeded'
    text_only=configure(h['r'],'deepseek','deepseek-v4-pro')
    follow=request(h,'继续分析原图。','read');follow['modelId']=text_only['id']
    seen=script(h,lambda *_:pytest.fail('cannot silently drop original image'))
    run=h['r'].agent_engine.submit(follow)['run'];out=wait(h,run)
    assert out['status']=='failed' and out['stopReason']=='MODEL_INPUT_UNSUPPORTED' and not seen


def test_changed_image_bytes_are_detected_before_following_model_request(h,monkeypatch):
    value,_,raw=image_request(h)
    def respond(body,n):
        assert n==1
        original_open=h['r'].agent_tools.reads.assets.open_content
        def corrupt(*a):
            content=original_open(*a);content.handle.close();content.handle=BytesIO(b'X'*len(raw));return content
        monkeypatch.setattr(h['r'].agent_tools.reads.assets,'open_content',corrupt)
        return call('project_overview',{})
    seen=script(h,respond);run=h['r'].agent_engine.submit(value)['run'];out=wait(h,run)
    assert out['status']=='failed' and out['stopReason']=='ASSET_FILE_CORRUPT' and len(seen)==1
