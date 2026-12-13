"""Content fields use the checked parser and existing draft/history/font mechanism."""
from copy import deepcopy
import pytest
from opendirector_contracts.catalog import ContractCatalog
from opendirector_backend.modules.motion.content import content_projection
from opendirector_backend.modules.motion.program import compile_program,needs_font,read_source
from opendirector_backend.modules.motion.generation_contract import fingerprint
from tests.support.motion_samples import sample
from tests.support.spatial_samples import sample as spatial,source
from .test_motion import runtime,new_node,working_edit,query
from .test_motion_sampled_effects import bundle_for


@pytest.mark.parametrize('bundle',[sample('brand'),sample('chart'),spatial('parallax'),spatial('orbit'),spatial('points'),spatial('shader'),bundle_for('text'),bundle_for('noise')])
def test_fields_are_typed_original_call_paths_and_preserve_checked_source(bundle):
    before=deepcopy(bundle);value=content_projection(bundle)
    ContractCatalog.shared_builtin().validate('urn:opendirector:contracts:v1:motion#/$defs/ContentProjection',value)
    assert value['items'] and bundle==before
    assert value['calls']==[dict(op=op,args=a) for op,a in read_source(bundle['source'])]
    for item in value['items']:
        call=item.get('call') if item['callIndex'] is None else value['calls'][item['callIndex']]
        assert call['args'][0]==item['layerId']
        for field in item['fields']:
            found=call['args']
            for key in field['path']:found=found[key]
            assert found==field['value']


def test_public_content_patch_is_draft_undoable_and_publishes_once(runtime):
    r=runtime;pid,nid=new_node(r);base=spatial('parallax')
    working_edit(r,pid,nid,dict(key='save',bundle=base));working_edit(r,pid,nid,dict(key='publish'))
    assert 'content' not in query(r,pid,'motion.get',nodeId=nid)
    result=query(r,pid,'motion.get',nodeId=nid,scope='working',includeContent=True,includeProgram=True)
    item=next(v for v in result['content']['items'] if v['label'].startswith('卡片文案'))
    calls=deepcopy(result['content']['calls']);call=calls[item['callIndex']];path=item['fields'][0]['path'];owner=call['args']
    for key in path[:-1]:owner=owner[key]
    owner[path[-1]]='编辑后的 OpenDirector 文案'
    patch=dict(format='motion.patch.v1',baseFingerprint=fingerprint(base),source=source([(c['op'],c['args']) for c in calls]))
    working_edit(r,pid,nid,dict(key='patch',patch=patch));changed=query(r,pid,'motion.get',nodeId=nid,scope='working')['bundle']
    assert changed['scene']==base['scene'] and changed['resources']==base['resources']
    assert len(r.projects.read(pid)['resultVersions'])==1
    working_edit(r,pid,nid,dict(key='undo'));assert query(r,pid,'motion.get',nodeId=nid,scope='working')['bundle']==base
    working_edit(r,pid,nid,dict(key='redo'));assert query(r,pid,'motion.get',nodeId=nid,scope='working')['bundle']==changed
    working_edit(r,pid,nid,dict(key='publish'));assert len(r.projects.read(pid)['resultVersions'])==2


def test_texture_only_text_freezes_same_font_for_preview_and_formal_output(runtime):
    r=runtime;pid,nid=new_node(r);bundle=spatial('parallax');calls=[(op,a) for op,a in read_source(bundle['source']) if op!='text'];bundle['source']=source(calls);bundle['scene']['layers']=[v for v in bundle['scene']['layers'] if v['id']=='world']
    assert needs_font(compile_program(bundle))
    working_edit(r,pid,nid,dict(key='save',bundle=bundle));working_edit(r,pid,nid,dict(key='publish'))
    value=query(r,pid,'motion.get',nodeId=nid,includeProgram=True)
    assert value['program'].get('fontFingerprint')
    _,_,configuration,_,_=r.motion_renders.frozen(r.projects.read(pid),dict(nodeId=nid))
    assert configuration['fontFingerprint']==value['program']['fontFingerprint']



def test_internal_camera_and_geometry_are_fields_without_new_public_tracks():
    bundle=spatial('parallax');value=content_projection(bundle)
    camera=next(v for v in value['items'] if v['id']=='world:camera')
    # Camera position is animated and must be edited through its animation item.
    assert not any(v['label'].startswith('相机位置') for v in camera['fields'])
    assert any(v['label']=='视场角（度）' for v in camera['fields'])
    card=next(v for v in value['items'] if v['id']=='world:object:card-0')
    assert any(v['label']=='宽度（世界单位）' for v in card['fields'])
    assert len(bundle['scene']['layers'])==2
