from copy import deepcopy
import json

import pytest
from opendirector_contracts import ContractCatalog,ContractError
from opendirector_backend.modules.motion.program import compile_program,read_source,SCHEMA
from tests.support.motion_samples import sample
from .test_motion import runtime,new_node,edit,working_edit,query

IMAGES=[{'assetId':f'10000000-0000-4000-8000-00000000000{i}','kind':'image','fingerprint':'sha256:'+str(i)*64} for i in (1,2)]


@pytest.mark.parametrize('kind',['brand','chart','images','transition'])
def test_extended_program_contract_and_nested_literals(kind):
    bundle=sample(kind,IMAGES if kind=='images' else ())
    program=compile_program(bundle)
    ContractCatalog.shared_builtin().validate(SCHEMA+'CompiledProgram',program)
    assert program['sourceFingerprint'].startswith('sha256:')
    assert any(c['op']=='tween' for c in program['calls'])


@pytest.mark.parametrize('suffix',[
    'api.tween("card","opacity",0,1,15,40,"linear");',
    'api.blur("group",10);', 'api.blur("card",65);',
    'api.shadow("card",0,0,65,"#000000");',
    'api.clip("group",[["L",0,0]]);',
    'api.clip("group",[["M",0,0],["C",0,0,0,0,2000,0]]);',
    'api.rect("card",0,0,100,100,0,{"type":"linear","from":[0,0],"to":[20,0],"stops":[{"at":1,"color":"#000000"},{"at":0,"color":"#ffffff"}]});',
    'api.path("card",[["M",0,0],["L",100,100]],"none","none",2);',
])
def test_invalid_effects_and_overlapping_segments_are_rejected(suffix):
    bundle=sample('brand');bundle['source']=bundle['source'].rstrip()[:-1]+suffix+'}'
    with pytest.raises(ContractError):compile_program(bundle)


def test_effects_and_multisegment_source_survive_editing_history_and_reopen(runtime):
    r=runtime;pid,nid=new_node(r);bundle=sample('transition')
    edit(r,pid,nid,{'key':'save','bundle':bundle})
    original=query(r,pid,'motion.get',nodeId=nid)['bundle']['source']
    working_edit(r,pid,nid,{'key':'transform','layerId':'group','pose':{'x':80,'y':40,'scale':.8,'rotation':15}})
    assert query(r,pid,'motion.get',nodeId=nid,scope='working')['bundle']['source']==original
    working_edit(r,pid,nid,{'key':'undo'})
    assert query(r,pid,'motion.get',nodeId=nid,scope='working')['bundle']==bundle
    working_edit(r,pid,nid,{'key':'redo'});working_edit(r,pid,nid,{'key':'publish'})
    r.projects.close_all()
    after=query(r,pid,'motion.get',nodeId=nid)['bundle']
    assert after['source']==original and after['scene']['layers'][0]['pose']['rotation']==15
