"""Agent generation through production adapters, with controlled provider responses."""
from copy import deepcopy
import json
import httpx
import pytest
from .test_text_generation import runtime,configure as text_model,imported
from .test_image_generation import configure as image_model,transport as image_http
from .test_video_generation import configure as video_model,transport as video_http,mp4,posts as video_posts
from .test_audio_generation import configure as audio_model,transport as audio_http,posts as audio_posts
from .test_models import sse
from .test_node_content import png
from .test_references import query
from .test_agent_generation import agent,ok,invoke
from opendirector_backend.modules.models.audio_voices import DEFAULT_VOICE


def configured(h,kind,prompt='生成测试内容',parameters=None):
    out=ok(h,'node_create',dict(kind=kind));nid=out['location']['nodeId']
    update(h,nid,prompt,parameters)
    return nid


def update(h,nid,prompt=None,parameters=None):
    cfg=ok(h,'generation_get',dict(nodeId=nid));args=dict(nodeId=nid,basisRef=cfg['basisRef'])
    if prompt is not None:args['promptParts']=[dict(type='text',text=prompt)]
    if parameters is not None:args['parameters']=parameters
    ok(h,'generation_save',args)


def reference(h,nid,source):
    basis=ok(h,'node_read',dict(nodeId=source));cfg=ok(h,'generation_get',dict(nodeId=nid))
    ok(h,'reference_add',dict(nodeId=nid,sourceNodeId=source,basisRef=cfg['basisRef'],sourceBasisRef=basis['basisRef']))


def submit(h,nid):
    pre=ok(h,'creation_preflight',dict(nodeId=nid));assert pre['data']['executionAvailable'],pre
    out=ok(h,'creation_submit',dict(nodeId=nid,basisRef=pre['basisRef']))
    assert out['data']['waitResult']['outcome']=='completed',out
    return out


def test_agent_text_generation_is_a_real_job_with_expanded_reference(runtime):
    r=runtime;text_model(r);r.jobs.start();pid=r.projects.create('文本适配器')['id'];h=agent(r,pid);seen=[]
    def response(req):seen.append(json.loads(req.content));return sse('节点模型生成的正式文本')
    r.models.adapter.transport=httpx.MockTransport(response)
    text=ok(h,'node_create',dict(kind='text'));sid=text['location']['nodeId']
    ok(h,'text_save',dict(nodeId=sid,basisRef=text['basisRef'],text='明确参考正文'))
    nid=configured(h,'text','根据参考生成');reference(h,nid,sid);out=submit(h,nid)
    assert '明确参考正文' in json.dumps(seen,ensure_ascii=False) and len(seen)==1
    state=r.projects.read(pid);assert len(state['jobs'])==1 and len(state['resultVersions'])==2
    assert out['location']['assetId'] in {a['id'] for a in state['assets']}


def test_agent_image_edit_uses_real_reference_and_dynamic_defaults(runtime):
    r=runtime;image_model(r);r.jobs.start();pid=r.projects.create('图片适配器')['id'];h=agent(r,pid)
    posts=[];gets=[];image_http(r,posts,gets)
    source=imported(r,pid,'image',png(128,128),'source.png')
    nid=configured(h,'image','把参考改为蓝色',dict(mode='image_edit',aspect_ratio='16:9'))
    reference(h,nid,source['id']);out=submit(h,nid)
    assert posts[0][0].endswith('/images/edits')
    assert posts[0][1]['images'][0]['image_url'].startswith('data:image/png;base64,')
    assert posts[0][1]['aspect_ratio']=='16:9' and posts[0][1]['n']==1
    assert out['location']['assetId'] and len(gets)==1


def test_agent_unsupported_reference_is_retained_and_preflight_has_no_submit_basis(runtime):
    r=runtime;audio_model(r);pid=r.projects.create('不支持的参考')['id'];h=agent(r,pid);calls=[];audio_http(r,calls)
    source=imported(r,pid,'image',png(128,128),'reference.png');nid=configured(h,'audio','朗读')
    reference(h,nid,source['id']);before=deepcopy(r.projects.read(pid));pre=ok(h,'creation_preflight',dict(nodeId=nid))
    assert not pre['data']['executionAvailable'] and pre['basisRef'] is None
    assert any(i['code']=='MODEL_INPUT_NOT_SUPPORTED' for i in pre['data']['issues'])
    assert r.projects.read(pid)==before and not calls and len(before['references'])==1


def test_agent_material_node_does_not_silently_become_generation_node(runtime):
    r=runtime;image_model(r);pid=r.projects.create('素材角色')['id'];h=agent(r,pid)
    source=imported(r,pid,'image',png(128,128),'material.png');cfg=ok(h,'generation_get',dict(nodeId=source['id']))
    out=invoke(h,'generation_save',dict(nodeId=source['id'],basisRef=cfg['basisRef'],promptParts=[dict(type='text',text='重画')]))
    # Public configuration may be retained, but the material role cannot submit.
    if out['status']=='succeeded':
        pre=ok(h,'creation_preflight',dict(nodeId=source['id']));assert not pre['data']['executionAvailable']
    assert next(n for n in r.projects.read(pid)['nodes'] if n['id']==source['id'])['binding']['role']=='material'
    assert not r.projects.read(pid)['jobs']


def test_agent_video_dynamic_schema_frames_default_and_formal_output(runtime,mp4):
    r=runtime;video_model(r);r.jobs.start();pid=r.projects.create('视频适配器')['id'];h=agent(r,pid);calls=[];video_http(r,mp4,calls)
    source=imported(r,pid,'image',png(256,256),'frame.png');nid=configured(h,'video','镜头缓慢推进',dict(mode='frames',ratio='adaptive'))
    reference(h,nid,source['id']);out=submit(h,nid)
    body=json.loads(video_posts(calls)[0].content)
    assert len(video_posts(calls))==1 and any(c['type']=='image_url' for c in body['content'])
    assert out['location']['assetId'] and out['data']['waitResult']['tasks'][0]['status']=='succeeded'


def test_agent_audio_official_voices_defaults_and_text_reference(runtime):
    r=runtime;m=audio_model(r);r.jobs.start();pid=r.projects.create('音频适配器')['id'];h=agent(r,pid);calls=[];audio_http(r,calls)
    voices=ok(h,'audio_voices',dict(modelConfigId=m['id']))['data'];assert len(voices['voices'])==6 and voices['defaultVoiceId']==DEFAULT_VOICE
    source=ok(h,'node_create',dict(kind='text'));sid=source['location']['nodeId'];ok(h,'text_save',dict(nodeId=sid,basisRef=source['basisRef'],text='欢迎来到创作空间。'))
    nid=configured(h,'audio','');reference(h,nid,sid);out=submit(h,nid)
    body=audio_posts(calls)[0][2];assert body['text']=='欢迎来到创作空间。' and body['voice_setting']['voice_id']==DEFAULT_VOICE
    assert out['location']['assetId'] and len(audio_posts(calls))==1


def test_agent_video_and_audio_invalid_parameters_do_not_use_paid_transport(runtime):
    r=runtime;video_model(r);audio_model(r);pid=r.projects.create('动态参数拒绝')['id'];h=agent(r,pid);calls=[]
    r.models.adapter.transport=httpx.MockTransport(lambda req:calls.append(req))
    for kind,parameters in [('video',{'duration':123}),('audio',{'voice_id':'unsupported'}),('audio',{'speed':2})]:
        made=ok(h,'node_create',dict(kind=kind));nid=made['location']['nodeId'];cfg=ok(h,'generation_get',dict(nodeId=nid))
        out=invoke(h,'generation_save',dict(nodeId=nid,basisRef=cfg['basisRef'],parameters=parameters,promptParts=[dict(type='text',text='测试')]))
        assert out['status']=='rejected' and out['error']['code']=='INVALID_PARAMETERS',out
    assert not calls and not r.projects.read(pid)['jobs']


def test_agent_queries_unsaved_video_mode_without_guessing_dependent_ratio_or_mutating(runtime):
    r=runtime;video_model(r);pid=r.projects.create('未保存动态选项')['id'];h=agent(r,pid);before=deepcopy(r.projects.read(pid))
    directory=ok(h,'generation_catalog',dict(kind='video',parameters={'mode':'frames'}))['data']
    cap=directory['items'][0]['capabilities'][0]
    assert cap['defaults']['ratio']=='adaptive' and cap['parameterSchema']['properties']['ratio']['enum']==['adaptive']
    assert r.projects.read(pid)==before
