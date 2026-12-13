"""6B: real shared admission and message projection, without enabling motion execution."""
from copy import deepcopy
from dataclasses import replace
import json
from types import SimpleNamespace

import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.jobs.executors import Executor
from opendirector_backend.modules.motion.authoring import messages
from opendirector_backend.modules.motion.program import compile_program
from opendirector_backend.modules.models.text_generation import messages as reference_messages
from .test_motion import runtime,new_node,edit,working_edit,query,submit,image_bundle
from .test_motion_stage2 import bind
from .test_text_generation import configure,setup,launch
from .test_references import add,create
from .test_models import sse


def enable_admission(r):
    """Isolated test seam. No test implementation is registered in production."""
    def never(*_):raise AssertionError('This test must not execute a motion model request')
    for key,adapter in list(r.generation.adapters.items()):
        if adapter.kind=='motion':r.generation.adapters[key]=replace(adapter,execute=never,executor_key='local.motion.generate',execution_available=None)
    r.jobs.executors._profiles['local.motion.generate']=Executor('local.motion.generate','1.0',('generation',),
        {'cancel':False,'reconcile':False,'resumeModes':[]},never)


def admission(r,pid,nid):
    base=query(r,pid,'generation.get',nodeId=nid)
    return submit(r,pid,'creation.submit',{'nodeId':nid,'specId':base['spec']['id'],'source':'generation'},base['expectedVersions'])


def frozen(r,pid):return r.projects.read(pid)['inputSnapshots'][-1]


def context(r,pid,snapshot):
    return SimpleNamespace(snapshot=snapshot,project_id=pid,check_stop=lambda:None,
                           coordinator=SimpleNamespace(publication=r.assets))


def test_empty_first_generation_freezes_geometry_font_and_prompt_without_opening_production(runtime):
    r=runtime;configure(r);pid,nid=new_node(r);bind(r,pid,nid)
    assert not query(r,pid,'creation.preflight',nodeId=nid)['executionAvailable']
    enable_admission(r)
    base=query(r,pid,'generation.get',nodeId=nid);spec=base['spec']
    result=submit(r,pid,'generation.save',{'nodeId':nid,'specId':spec['id'],'promptParts':[{'type':'text','text':'制作软件介绍'}],
        **{k:spec[k] for k in ['modelBinding','parameterSchemaKey','parameters']}},base['expectedVersions'])
    assert result['outcome']=='applied',result
    assert admission(r,pid,nid)['outcome']=='accepted'
    value=frozen(r,pid);config=value['configuration']['motionGeneration']
    assert config['base'] is None and config['resources']==[]
    assert config['fontFingerprint']==r.motion_frames.font.fingerprint()
    payload=messages(context(r,pid,value))
    assert payload[0]['role']=='system' and '受控' in payload[0]['content']
    assert '"width":1280' in payload[0]['content'] and '制作软件介绍' in json.dumps(payload,ensure_ascii=False)
    fixed=json.loads(payload[0]['content'].split('固定生成依据：\n',1)[1])
    assert fixed['output']=={k:config['output'][k] for k in ['width','height','frameRate']}|dict(totalFrames=240)
    assert fixed['authorProtocol']['format']=='motion.author.v1' and 'requiredFields' not in fixed
    assert '合法格式示例' not in payload[0]['content']


@pytest.mark.parametrize('self_reference',[False,True])
def test_current_formal_base_self_reference_and_resource_closure_are_frozen_once(runtime,self_reference):
    r=runtime;configure(r);pid,nid=new_node(r);bundle,_=image_bundle(r,pid)
    rid=edit(r,pid,nid,{'key':'save','bundle':bundle})['location']['resultVersionId']
    bind(r,pid,nid)
    if self_reference:add(r,pid,nid,nid)
    enable_admission(r);receipt=admission(r,pid,nid);assert receipt['outcome']=='accepted',receipt
    snapshot=frozen(r,pid);config=snapshot['configuration']['motionGeneration']
    assert config['base']['resultVersionId']==rid and config['resources']==list(bundle['resources'].values())
    assert len(snapshot['resolvedInputs'])==2
    motion=next(row for row in snapshot['resolvedInputs'] if row['asset']['kind']=='motion')
    assert motion['referenceId'] is not None if self_reference else motion['role']=='motion.base'
    before=deepcopy(snapshot)
    payload=messages(context(r,pid,snapshot));encoded=json.dumps(payload,ensure_ascii=False)
    assert '当前正式分镜' in encoded
    from opendirector_backend.modules.motion.author_document import project_author
    assert json.loads(payload[1]['content'][-1]['text'].split('\n',2)[-1])==project_author(bundle)
    assert not any(b['type'] in {'image_url','video_url'} for b in payload[1]['content'])
    scoped=messages(context(r,pid,snapshot),include_media=False,include_motion_base=False)
    last=scoped[1]['content'][-1]['text']
    if self_reference:assert json.loads(last.split('\n',2)[-1])==project_author(bundle)
    else:assert '已校验并冻结' in last and bundle['source'] not in last and motion['asset']['fingerprint'] in last
    assert snapshot==before
    working_edit(r,pid,nid,{'key':'move','layerId':'card','start':0})
    assert frozen(r,pid)==before
    assert admission(r,pid,nid)['error']['code']=='MOTION_DRAFT_PENDING'
    assert len(r.projects.read(pid)['jobs'])==1


def test_motion_reference_uses_text_wire_kind_and_keeps_dependency_identity(runtime):
    r=runtime;pid,target,_=setup(r,name='deepseek-v4-pro')
    nid=submit(r,pid,'node.create',{'kind':'motion','position':{'x':0,'y':0}})['location']['nodeId']
    bundle,_=image_bundle(r,pid);edit(r,pid,nid,{'key':'save','bundle':bundle})
    add(r,pid,nid,target['id']);seen=[]
    r.models.adapter.transport=httpx.MockTransport(lambda request:(seen.append(json.loads(request.content)) or sse('已分析受控分镜')))
    final,_,_=launch(r,pid,target)
    assert final['task']['job']['status']=='succeeded',final
    assert final['adoptions'][0]['outcome']=='adopted'
    snapshot=final['inputSnapshot'];assert snapshot['resolvedInputs'][0]['asset']['kind']=='motion'
    assert snapshot['resolvedInputs'][1]['role']=='motion.resource'
    blocks=seen[0]['messages'][0]['content']
    assert all(b['type']=='text' for b in blocks) and 'api.image' in blocks[-1]['text']
    assert '不是视频' in blocks[-1]['text'] and not r.projects.read(pid)['jobs'][0]['outputs'][0]['asset']['kind']=='video'


@pytest.mark.parametrize('kind',['image','video','audio'])
def test_media_adapters_reject_direct_motion_inputs_with_export_guidance(runtime,kind):
    r=runtime;pid,nid=new_node(r);bundle,_=image_bundle(r,pid)
    edit(r,pid,nid,{'key':'save','bundle':bundle});state=r.projects.read(pid)
    result=next(v for v in state['resultVersions'] if v['nodeId']==nid)
    asset=next(a for a in state['assets'] if a['id']==result['asset']['assetId'])
    row={'asset':result['asset'],'metadata':asset['metadata'],'referenceId':'unused',
         'sourceTrace':{'title':'动效参考'}}
    adapter=next(a for a in r.generation.adapters.values() if a.kind==kind)
    profile=SimpleNamespace(kind=kind,model={'capabilityKey':adapter.key})
    with pytest.raises(ContractError,match='MODEL_INPUT_NOT_SUPPORTED') as error:r.generation.validate_inputs(profile,[row])
    assert '请先导出为视频' in error.value.message
