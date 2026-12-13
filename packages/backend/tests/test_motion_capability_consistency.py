"""Contract and runtime failures share precise fields without weakening checks."""
from copy import deepcopy

import pytest
from opendirector_contracts import ContractCatalog, ContractError
from opendirector_backend.modules.motion.author_document import compile_author, project_author
from opendirector_backend.modules.motion.author_protocol import protocol
from opendirector_backend.modules.motion.diagnostics import author_failures, related_failures
from opendirector_backend.modules.motion.operations import FIELDS, METHODS, EASES, SPATIAL_EASES
from opendirector_backend.modules.motion.program import SCHEMA, compile_program, read_source
from opendirector_backend.modules.motion.author_document import encode_calls
from tests.support.motion_samples import sample
from .test_motion_author_document import output


def gradient():
    return dict(type='linear', **{'from':[0,0], 'to':[100,0]},
                stops=[dict(at=0,color='#00ffff'),dict(at=1,color='#ff00ff')])


def test_bad_gradient_is_rejected_at_author_boundary_with_color_stop_path():
    doc=project_author(sample('brand'))
    call=next(c for l in doc['layers'] for c in l['content'] if c['op']=='rect')
    fill=gradient();fill['stops'][0]['offset']=fill['stops'][0].pop('at');call['fill']=fill
    errors=author_failures(doc)
    assert any('/fill/stops/0' in e['path'] and 'at' in e['message'] for e in errors)
    with pytest.raises(ContractError) as caught:compile_author(doc,output(sample('brand')))
    assert '/fill/stops/0' in caught.value.path


def test_invalid_runtime_gradient_points_to_argument_and_is_retained_in_related_diagnostics():
    bundle=deepcopy(sample('brand'));calls=read_source(bundle['source'])
    at=next(i for i,(op,args) in enumerate(calls) if op=='rect')
    fill=gradient();fill['stops'][0]['offset']=fill['stops'][0].pop('at');calls[at][1][-1]=fill
    bundle['source']=encode_calls(calls)
    with pytest.raises(ContractError) as caught:compile_program(bundle)
    assert f'/source/calls/{at}/args/6/stops/0' in caught.value.path
    assert caught.value.details['field'].startswith('fill/stops/0')
    related=related_failures(bundle)
    assert any(e['path']==caught.value.path and e.get('expected') for e in related)


@pytest.mark.parametrize('op,field,bad',[('tween','ease','unknown'),('tween','property','rotationY')])
def test_invalid_enum_reports_its_field_instead_of_unrelated_union_variants(op,field,bad):
    doc=project_author(sample('brand'))
    call=next(c for l in doc['layers'] for c in l['content'] if c['op']==op);call[field]=bad
    rows=author_failures(doc)
    assert rows and rows[0]['path'].endswith('/'+field)


def test_protocol_exposes_registered_fields_and_distinct_spatial_eases():
    p=protocol();defs=p['definitions']
    assert defs['SpatialEase']['enum']==list(ContractCatalog.shared_builtin().schema(SCHEMA+'SpatialEase')['enum'])
    assert 'expo.out' in EASES and 'expo.out' not in SPATIAL_EASES
    assert all(METHODS[op]==len(fields)+1 for op,fields in FIELDS.items())
    assert 'Gradient' in defs and 'Paint' in defs


def test_contract_owned_defaults_preserve_optional_path_fields():
    doc=dict(format='motion.author.v1',background='transparent',layers=[dict(id='line',content=[
        dict(op='path',segments=[['M',0,0],['L',100,100]],stroke='#ffffff')])])
    bundle=compile_author(doc,output(sample('brand')))['bundle']
    call=next(c for c in compile_program(bundle)['calls'] if c['op']=='path')
    assert call['args'][2:]==['none','#ffffff',1]


def test_schema_error_and_total_call_budget_are_reported_in_one_author_diagnostic_batch():
    doc=project_author(sample('brand'));layer=doc['layers'][0]
    layer['content']=[dict(op='rect',x=0,y=0,width=10,height=10,fill='#ffffff') for _ in range(512)]
    layer['content'].append(dict(op='tween',property='opacity',**{'from':0,'to':1},endFrame=30,ease='power2.in'))
    rows=author_failures(doc)
    assert any(v['path'].endswith('/ease') for v in rows)
    budget=next(v for v in rows if v.get('field')=='totalCalls')
    assert int(budget['actual'])>int(budget['expected'])==512
