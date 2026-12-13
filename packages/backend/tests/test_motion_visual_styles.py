"""Visual directions use public parameters, frozen requests and both shared hosts."""
from copy import deepcopy
import pytest
from opendirector_contracts import ContractCatalog, ContractError
from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
from opendirector_backend.modules.motion.generation_contract import configuration, validate_configuration
from opendirector_backend.modules.motion.authoring import messages
from opendirector_backend.modules.motion.parameters import DEFAULTS, REF, estimate
from opendirector_backend.modules.motion.styles import IDS, PRESETS, choices
from .test_motion import runtime, new_node, query, submit
from .test_motion_stage2 import bind
from .test_text_generation import configure
from .test_motion_generation_inputs import enable_admission, admission, frozen, context


def test_style_catalog_schema_and_geometry_have_one_consistent_boundary():
    schema=ContractCatalog.builtin().schema(REF)
    assert tuple(schema['properties']['visualStyle']['enum'])==IDS
    assert [r['const'] for r in choices()]==list(IDS) and DEFAULTS['visualStyle']=='none'
    assert len(IDS)==8 and len(set(IDS))==8
    assert all(r['directive'] and r['description'] for r in PRESETS)
    for identity in IDS:
        params={**DEFAULTS,'visualStyle':identity}
        ContractCatalog.builtin().validate(REF,params)
        assert estimate(params)==estimate(DEFAULTS)


def test_styles_are_public_saved_parameters_not_result_edits(runtime):
    r=runtime;configure(r);pid,nid=new_node(r)
    directory=query(r,pid,'generation.catalog',nodeId=nid)
    cap=directory['items'][0]['capabilities'][0]
    assert cap['defaults']['visualStyle']=='none'
    assert cap['parameterSchema']['properties']['visualStyle']['oneOf']==choices()
    assert 'directive' not in str(cap['parameterSchema'])
    for identity in IDS:
        assert bind(r,pid,nid,{**DEFAULTS,'visualStyle':identity})['outcome']=='applied'
        assert query(r,pid,'generation.get',nodeId=nid)['spec']['parameters']['visualStyle']==identity
    before=deepcopy(r.projects.read(pid))
    assert bind(r,pid,nid,{**DEFAULTS,'visualStyle':'unknown'})['outcome']=='rejected'
    after=r.projects.read(pid)
    assert after['generationSpecs']==before['generationSpecs'] and not after['resultVersions'] and not after['jobs']
    r.projects.close_all()
    assert query(r,pid,'generation.get',nodeId=nid)['spec']['parameters']['visualStyle']=='explainer'


def test_style_configuration_is_immutable_versioned_and_matches_parameters():
    from uuid import uuid4
    for identity in IDS:
        params={**DEFAULTS,'visualStyle':identity}
        fixed=configuration(params,working_document=dict(id=str(uuid4()),revision=1),font_fingerprint='sha256:'+'a'*64)
        validate_configuration(fixed,params)
        if identity=='none':assert 'visualStyle' not in fixed
        else:
            assert fixed['visualStyle']['id']==identity
            changed=deepcopy(fixed);changed['visualStyle']['version']='future-version'
            changed['visualStyle']['directive']='Frozen future direction'
            # History validates its own versioned evidence, not today's directory text.
            validate_configuration(changed,params)
            with pytest.raises(ContractError,match='MOTION_GENERATION_STYLE'):
                validate_configuration(fixed,{**params,'visualStyle':'none'})


def test_admission_messages_and_recovery_use_frozen_style_on_both_hosts(runtime,monkeypatch):
    r=runtime;configure(r);enable_admission(r);pid,nid=new_node(r)
    assert bind(r,pid,nid,{**DEFAULTS,'visualStyle':'commercial'})['outcome']=='applied'
    base=query(r,pid,'generation.get',nodeId=nid);spec=base['spec']
    assert submit(r,pid,'generation.save',dict(nodeId=nid,specId=spec['id'],
        promptParts=[dict(type='text',text='介绍 OpenDirector，背景用白色，只展示一个标题。')],
        **{k:spec[k] for k in ['modelBinding','parameterSchemaKey','parameters']}),base['expectedVersions'])['outcome']=='applied'
    assert admission(r,pid,nid)['outcome']=='accepted'
    snapshot=frozen(r,pid);fixed=snapshot['configuration']['motionGeneration']
    assert fixed['visualStyle']['id']=='commercial'
    request=messages(context(r,pid,snapshot));original=deepcopy(snapshot)
    assert '本次选定的视觉风格' in request[0]['content'] and '用户明确的文案' in request[0]['content']
    assert '背景用白色' in str(request)
    modified=deepcopy(snapshot);modified['configuration']['motionGeneration']['visualStyle']['directive']='different'
    assert snapshot_fingerprint(modified)!=snapshot['inputFingerprint']
    monkeypatch.setitem(next(p for p in PRESETS if p['id']=='commercial'),'directive','Future unrelated direction')
    assert messages(context(r,pid,snapshot))==request
    for stage in ['continue','repair','refine']:
        payload=messages(context(r,pid,snapshot),stage=stage)[0]['content']
        assert fixed['visualStyle']['directive'] in payload and 'Future unrelated direction' not in payload
        if stage!='continue':assert '风格表现不足不是代码非法错误' in payload
    r.projects.close_all()
    assert frozen(r,pid)==original


def test_no_preset_does_not_inject_a_specific_direction(runtime):
    r=runtime;configure(r);enable_admission(r);pid,nid=new_node(r)
    assert bind(r,pid,nid)['outcome']=='applied'
    base=query(r,pid,'generation.get',nodeId=nid);spec=base['spec']
    submit(r,pid,'generation.save',dict(nodeId=nid,specId=spec['id'],promptParts=[dict(type='text',text='介绍 OpenDirector')],
        **{k:spec[k] for k in ['modelBinding','parameterSchemaKey','parameters']}),base['expectedVersions'])
    assert admission(r,pid,nid)['outcome']=='accepted'
    snapshot=frozen(r,pid)
    assert 'visualStyle' not in snapshot['configuration']['motionGeneration']
    assert '本次选定的视觉风格' not in messages(context(r,pid,snapshot))[0]['content']


def test_agent_model_switch_preserves_motion_parameters_and_public_submission(runtime):
    from .test_agent_generation import agent,ok
    r=runtime;first=configure(r);second=configure(r,provider='minimax',name='MiniMax-M4');enable_admission(r)
    pid=r.projects.create('风格公共入口')['id'];h=agent(r,pid)
    made=ok(h,'node_create',dict(kind='motion'));nid=made['location']['nodeId']
    base=ok(h,'generation_get',dict(nodeId=nid))
    params=dict(ratio='9:16',resolution='1080p',duration=12,visualStyle='storybook')
    ok(h,'generation_save',dict(nodeId=nid,basisRef=base['basisRef'],modelConfigId=first['id'],
        promptParts=[dict(type='text',text='介绍 OpenDirector')],parameters=params))
    base=ok(h,'generation_get',dict(nodeId=nid))
    ok(h,'generation_save',dict(nodeId=nid,basisRef=base['basisRef'],modelConfigId=second['id']))
    saved=query(r,pid,'generation.get',nodeId=nid)
    assert saved['spec']['parameters']==params and saved['spec']['modelBinding']['modelConfigId']==second['id']
    # A normal public command can change only the style while keeping the other fields.
    spec=saved['spec'];cancelled={**params,'visualStyle':'none'}
    assert submit(r,pid,'generation.save',dict(nodeId=nid,specId=spec['id'],parameters=cancelled,
        **{k:spec[k] for k in ['modelBinding','parameterSchemaKey','promptParts']}),saved['expectedVersions'])['outcome']=='applied'
    base=ok(h,'generation_get',dict(nodeId=nid))
    ok(h,'generation_save',dict(nodeId=nid,basisRef=base['basisRef'],parameters=dict(visualStyle='editorial')))
    pre=ok(h,'creation_preflight',dict(nodeId=nid))
    sent=ok(h,'creation_submit',dict(nodeId=nid,basisRef=pre['basisRef'],wait=False))
    snapshot=frozen(r,pid)
    assert snapshot['configuration']['spec']['parameters']=={**params,'visualStyle':'editorial'}
    assert snapshot['configuration']['motionGeneration']['visualStyle']['id']=='editorial'
    assert sent['data']['jobId']==r.projects.read(pid)['jobs'][0]['id']
