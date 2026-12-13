"""Progress, independent purpose limits, and atomic author repairs."""
from copy import deepcopy

import pytest

from opendirector_contracts import ContractError
from opendirector_backend.modules.motion.author_document import apply_author_patch, PATCH_FORMAT, fingerprint, encode_calls
from opendirector_backend.modules.motion.program import read_source
from opendirector_backend.modules.motion.repair_policy import admit, progress
from opendirector_backend.modules.motion.generation_contract import configuration
from opendirector_backend.modules.motion.diagnostics import related_failures
from tests.support.motion_samples import sample


def fixed():
    return configuration({}, working_document={'id':'00000000-0000-4000-8000-000000000001','revision':1},font_fingerprint='sha256:'+'a'*64)


def record(n, errors, fingerprint=None, stage='check'):
    return dict(round=n,stage=stage,code='MOTION_SOURCE_ARGUMENT',repairable=True,candidateFingerprint=fingerprint,
                related=[dict(code='MOTION_SOURCE_ARGUMENT',path='/source/calls/'+str(i),layerId='layer',field='rect:'+str(i),message='bad coordinate') for i in errors])


def test_progress_tracks_resolved_related_errors_and_stops_cosmetic_or_repeating_changes():
    state=dict(rounds=[dict(purpose='generate'),dict(purpose='repair')],diagnostics=[record(0,[1,2]),record(1,[2])])
    assert progress(state);admit(state,fixed(),'repair')
    state['diagnostics'].append(record(2,[2],fingerprint='sha256:'+'b'*64))
    assert not progress(state)
    with pytest.raises(ContractError,match='MOTION_REPAIR_NO_PROGRESS'):admit(state,fixed(),'repair')


def test_precise_fields_distinguish_resolved_errors_without_rewarding_value_only_changes():
    before=record(0,[1,2],fingerprint='sha256:'+'a'*64)
    before['related'][0].update(field='fill/stops/0/at',expected='required at',actual='offset')
    before['related'][1].update(field='ease',expected='registered easing',actual='unknown')
    after=deepcopy(before);after.update(round=1,candidateFingerprint='sha256:'+'b'*64)
    after['related'][0]['actual']='another-invalid-value'
    assert not progress(dict(diagnostics=[before,after]))
    after['related'].pop(0)
    assert progress(dict(diagnostics=[before,after]))


def test_proven_call_budget_reduction_is_progress_but_does_not_raise_the_limit():
    def budget(n,count):return dict(round=n,stage='check',code='MOTION_SOURCE_BUDGET',repairable=True,
        candidateFingerprint='sha256:'+str(n)*64,field='totalCalls',path='/layers',expected='512',actual=str(count))
    assert progress(dict(diagnostics=[budget(0,585),budget(1,540)]))
    assert not progress(dict(diagnostics=[budget(0,585),budget(1,590)]))
    assert not progress(dict(diagnostics=[budget(0,585),budget(1,585)]))


def test_four_repairs_and_one_visual_request_have_separate_limits_and_six_total():
    state=dict(rounds=[dict(purpose='generate')],diagnostics=[record(0,list(range(5)))])
    for i in range(4):
        admit(state,fixed(),'repair');state['rounds'].append(dict(purpose='repair'))
        state['diagnostics'].append(record(i+1,list(range(i+1,5))))
    with pytest.raises(ContractError,match='MOTION_GENERATION_BUDGET'):admit(state,fixed(),'repair')
    admit(state,fixed(),'refine');state['rounds'].append(dict(purpose='refine'))
    with pytest.raises(ContractError,match='MOTION_GENERATION_BUDGET'):admit(state,fixed(),'refine')
    assert len(state['rounds'])==6


def test_refinement_does_not_spend_a_technical_slot_but_cannot_repeat():
    state=dict(rounds=[dict(purpose='generate'),dict(purpose='refine')],diagnostics=[])
    with pytest.raises(ContractError,match='MOTION_GENERATION_BUDGET'):admit(state,fixed(),'refine')


def test_multiple_time_and_drawing_errors_are_reported_without_mutation():
    b=sample('brand');b['scene']['layers'][1]['start']=b['scene']['duration']
    b['scene']['layers'][2]['start']=b['scene']['duration']
    calls=read_source(b['source']);next(a for op,a in calls if op=='rect' and a[0]=='card')[2]=9999
    b['source']=encode_calls(calls)
    before=deepcopy(b);rows=related_failures(b)
    assert b==before and len([r for r in rows if r['code']=='MOTION_TIME_RANGE'])==2
    assert any(r.get('field','').startswith('rect:') for r in rows)
    assert len(related_failures(b,maximum=1))==1


def test_author_patch_targets_actual_json_paths_and_rejection_is_atomic():
    b={'format':'motion.author.v1','background':'transparent','layers':[dict(id='first',startFrame=.5)]}
    patch=dict(format=PATCH_FORMAT,baseFingerprint=fingerprint(b),changes=[dict(path='/layers/0/startFrame',value=0)])
    fixed_doc=apply_author_patch(b,patch)
    assert fixed_doc['layers'][0]['startFrame']==0 and b['layers'][0]['startFrame']==.5
    patch['changes'].append(dict(path='/layers/9/content',value=[]))
    with pytest.raises(ContractError,match='MOTION_PATCH_FIELD'):apply_author_patch(b,patch)
    assert b['layers'][0]['startFrame']==.5
    patch['baseFingerprint']='sha256:'+'b'*64
    with pytest.raises(ContractError,match='MOTION_PATCH_BASE'):apply_author_patch(b,patch)


def test_author_schema_errors_are_bounded_and_resolve_the_selected_call_variant():
    from opendirector_backend.modules.motion.diagnostics import author_failures
    doc={'format':'motion.author.v1','background':'transparent','layers':[
        dict(id='title',startFrame=.5,content=[dict(op='rect',x='wrong',y=0,width=10,height=10,fill='#ffffff')]),
        dict(id='other',durationFrames=-1)]}
    errors=author_failures(doc)
    assert any(v['path']=='/layers/0/startFrame' for v in errors)
    assert any(v['path']=='/layers/0/content/0/x' and v['layerId']=='title' for v in errors)
    assert any(v['path']=='/layers/1/durationFrames' for v in errors)
    assert len(author_failures(doc,maximum=1))==1


def test_repair_context_keeps_author_but_only_diagnostic_source_mappings():
    import json
    from types import SimpleNamespace
    from opendirector_backend.modules.motion.generation import MotionGeneration
    from opendirector_backend.modules.motion.generation_contract import fingerprint
    from opendirector_backend.modules.motion.author_document import compile_author
    author=dict(format='motion.author.v1',background='transparent',layers=[dict(id='subject',content=[
        dict(op='rect',x=0,y=0,width=10,height=10,fill='#ffffff') for _ in range(420)])])
    compilation=compile_author(author,fixed()['output'],[]);mappings=compilation['sourceMap']
    artifacts={'author':json.dumps(author).encode(),'compilation':json.dumps(compilation).encode(),'candidate':json.dumps(compilation['bundle']).encode()}
    g=object.__new__(MotionGeneration);g.candidates=SimpleNamespace(read=lambda _p,_j,a:artifacts[a['token']])
    bad=dict(stage='check',code='MOTION_SOURCE_ARGUMENT',repairable=True,path='/source/calls/7',related=[dict(path='/source/calls/9')])
    state=dict(rounds=[],candidate=dict(token='candidate',fingerprint=compilation['candidateFingerprint']),author=dict(token='author',fingerprint=fingerprint(author)),compilation=dict(token='compilation'),diagnostics=[bad,dict(stage='check',code='MOTION_CONTEXT_BUDGET',repairable=False)])
    context=SimpleNamespace(project_id='p',job_id='j',snapshot={'configuration':{'motionGeneration':fixed()}})
    feedback=g.repair_messages(context,state)
    value=json.loads(feedback[0]['content'].split('\n',1)[1])
    assert value['author']==author and value['diagnostics']==[bad]
    assert [m['callIndex'] for m in value['sourceMap']]==[7,9]
    assert len(mappings)==421 and 'layerId' not in mappings[0]
    assert value['callBudget']==dict(compiledCalls=421,maximum=512)


def test_related_errors_include_invalid_group_styles_alongside_geometry():
    b=sample('brand');parent=deepcopy(b['scene']['layers'][0]);parent['id']='parent'
    b['scene']['layers'][0]['parentId']='parent';b['scene']['layers'].append(parent)
    calls=read_source(b['source']);calls.insert(1,('style',['parent',dict(fontWeight=700)]))
    calls.append(('oval',['parent',0,0,20,20,'#ffffff']))
    b['source']=encode_calls(calls);rows=related_failures(b)
    assert any(v['field'].startswith('style:') and v['layerId']=='parent' for v in rows)
    assert any(v['field'].startswith('oval:') and v['layerId']=='parent' for v in rows)


def test_author_append_is_bounded_atomic_and_keeps_existing_indices():
    base=dict(format='motion.author.v1',background='transparent',layers=[dict(id='a')])
    patch=dict(format=PATCH_FORMAT,baseFingerprint=fingerprint(base),changes=[dict(path='/layers/1',value=dict(id='b')),
        dict(path='/layers/-',value=dict(id='c')),dict(path='/layers/-',value=dict(id='d'))])
    result=apply_author_patch(base,patch)
    assert [v['id'] for v in result['layers']]==['a','b','c','d'] and base['layers']==[dict(id='a')]
    patch['changes'].append(dict(path='/layers/99',value=dict(id='bad')))
    with pytest.raises(ContractError,match='MOTION_PATCH_FIELD'):apply_author_patch(base,patch)
    assert base['layers']==[dict(id='a')]
