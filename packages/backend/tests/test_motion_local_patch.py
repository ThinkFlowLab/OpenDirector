"""Shared command and harness repair patches preserve identities and publication."""
from copy import deepcopy
import json
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.motion.generation_contract import fingerprint
from opendirector_backend.modules.motion.patching import apply_patch
from opendirector_backend.modules.motion.program import compile_program,read_source
from .test_motion import runtime,new_node,working_edit,edit_request,query
from .test_motion_generation_recovery import configured,start,done,Frames,response
from .test_motion_stage4_outputs import control
from .test_models import sse
from tests.support.motion_samples import sample
from .motion_author_fixtures import author,canonical


def patch_for(bundle,**values):return dict(format='motion.patch.v1',baseFingerprint=fingerprint(bundle),**values)


def test_patch_changes_only_targeted_layer_and_rejects_stale_or_duplicate_ids():
    base=sample('brand');identity=base['scene']['layers'][0]['id'];before=deepcopy(base)
    patch=patch_for(base,layers=[dict(layerId=identity,changes={'label':'仅修改此项'})])
    changed=apply_patch(base,patch);assert base==before
    assert changed['scene']['layers'][0]['label']=='仅修改此项'
    assert changed['source']==base['source'] and changed['resources']==base['resources']
    assert changed['scene']['layers'][1:]==base['scene']['layers'][1:]
    with pytest.raises(ContractError,match='MOTION_PATCH_BASE'):apply_patch(changed,patch)
    patch=patch_for(base,layers=[dict(layerId=identity,changes={'start':0})]*2)
    with pytest.raises(ContractError,match='MOTION_PATCH_LAYER'):apply_patch(base,patch)


def test_local_call_can_fix_arity_but_not_ownership_or_background():
    base=sample('brand');calls=read_source(base['source']);at=next(i for i,(op,args) in enumerate(calls) if op=='rect')
    args=deepcopy(calls[at][1]);args[-1]='#123456'
    patch=patch_for(base,calls=[{'index':at,'call':{'op':'rect','args':args}}]);changed=apply_patch(base,patch)
    compiled=compile_program(changed);assert compiled['calls'][at]['args'][-1]=='#123456'
    assert base['scene']==changed['scene'] and base['resources']==changed['resources']
    patch['calls'][0]['call']['args'][0]='unrelated'
    with pytest.raises(ContractError,match='MOTION_PATCH_CALL'):apply_patch(base,patch)


def test_only_explicit_unknown_fields_can_be_removed_without_sanitizing_a_candidate():
    base=sample('brand');bad=deepcopy(base);bad['scene']['layersNote']='invalid generated field'
    result=apply_patch(bad,patch_for(bad,removeFields=['/scene/layersNote']))
    assert result==base and 'layersNote' in bad['scene']
    with pytest.raises(ContractError,match='MOTION_PATCH_FIELD'):
        apply_patch(base,patch_for(base,removeFields=['/source']))


def test_public_patch_uses_working_undo_redo_and_one_explicit_publication(runtime):
    r=runtime;pid,nid=new_node(r);base=sample('brand')
    working_edit(r,pid,nid,dict(key='save',bundle=base));working_edit(r,pid,nid,dict(key='publish'))
    identity=base['scene']['layers'][0]['id']
    patch=patch_for(base,layers=[dict(layerId=identity,changes={'label':'保留身份'})])
    command=edit_request(r,pid,nid,dict(key='patch',patch=patch));out=r.commands.submit(command)
    assert out['outcome']=='applied' and r.commands.submit(command)==out
    assert len(r.projects.read(pid)['resultVersions'])==1
    working_edit(r,pid,nid,dict(key='undo'));assert query(r,pid,'motion.get',nodeId=nid,scope='working')['bundle']==base
    working_edit(r,pid,nid,dict(key='redo'))
    changed=query(r,pid,'motion.get',nodeId=nid,scope='working')['bundle']
    assert changed['scene']['layers'][0]['label']=='保留身份'
    stale=edit_request(r,pid,nid,dict(key='patch',patch=patch));assert r.commands.submit(stale)['outcome']=='rejected'
    working_edit(r,pid,nid,dict(key='publish'));assert len(r.projects.read(pid)['resultVersions'])==2


@pytest.mark.parametrize('recover',[False,True])
def test_harness_local_repair_and_derived_candidate_rebuild_do_not_resend(runtime,recover):
    r=runtime;valid=canonical(sample('brand'));bad=author(valid);bad['layers'][0]['sourceInFrame']=.5
    fixed=dict(format='motion.author.patch.v1',baseFingerprint=fingerprint(bad),changes=[dict(path='/layers/0/sourceInFrame',value=0)]);calls=[];port=Frames(r)
    def model(req):
        wire=json.loads(req.content);calls.append(wire)
        return response(bad) if len(calls)==1 else sse(json.dumps(fixed))
    pid,nid,_,generator,_,found=configured(r,model,frames=port)
    if recover:port.missing=True
    jid=start(r,pid,nid);job=done(r,pid,jid)
    assert len(calls)==2,job
    cp=job['checkpoint']['motionGeneration'];last=cp['rounds'][-1]
    assert last['purpose']=='repair' and last['baseAuthor']['fingerprint']==fingerprint(bad)
    assert last['response']['sizeBytes']<cp['rounds'][0]['response']['sizeBytes']
    scope=json.loads(calls[1]['messages'][-1]['content'].split('\n',1)[1]);assert scope['author']['layers'][0]['id']==bad['layers'][0]['id']
    if recover:
        assert job['error']['code']=='MOTION_RENDERER_UNAVAILABLE'
        (generator.candidates.directory(pid,jid)/(cp['candidate']['token']+'.content')).unlink()
        port.missing=False;control(r,pid,jid,'resume');job=done(r,pid,jid,2)
    assert job['status']=='interrupted' and job['checkpoint']['motionGeneration']['evidence']['passed'],job
    assert len(calls)==2 and json.loads(found[-1])==valid
    assert not r.projects.read(pid)['assets']


def test_missing_required_layers_requests_author_repair_without_inventing_content(runtime):
    r=runtime;valid=canonical(sample('brand'));bad=author(valid);del bad['layers'];calls=[]
    def model(req):
        calls.append(json.loads(req.content));return response(bad if len(calls)==1 else valid)
    pid,nid,_,_,_,found=configured(r,model);jid=start(r,pid,nid);job=done(r,pid,jid)
    assert job['status']=='interrupted' and len(calls)==2 and json.loads(found[0])==valid,job
    repair=calls[1]['messages'][-1]['content'];assert '完整motion.author.v1' in repair and 'layers' in repair
    original=json.loads(repair.split('\n',1)[1])['author'];assert 'layers' not in original
    assert not r.projects.read(pid)['assets']


@pytest.mark.parametrize('scene',[None,{},dict(layers=[{}])])
def test_patch_against_missing_layer_structure_is_a_repair_diagnostic(scene):
    bad=sample('brand');bad['scene']=scene
    with pytest.raises(ContractError,match='MOTION_PATCH_STRUCTURE'):
        apply_patch(bad,patch_for(bad))


def test_rejected_author_patch_preserves_base_and_stops_without_blind_retries(runtime):
    r=runtime;bad=author(sample('brand'));bad['layers'][0]['sourceInFrame']=.5;seen=[]
    patch=dict(format='motion.author.patch.v1',baseFingerprint=fingerprint(bad),changes=[dict(path='/layers/99/label',value='invalid')])
    def model(req):
        seen.append(json.loads(req.content))
        return response(bad) if len(seen)==1 else sse(json.dumps(patch))
    pid,nid,_,generator,_,found=configured(r,model);jid=start(r,pid,nid);job=done(r,pid,jid)
    assert job['status']=='failed' and job['error']['code']=='MOTION_REPAIR_NO_PROGRESS' and len(seen)==2,job
    cp=job['checkpoint']['motionGeneration']
    assert cp['author']['fingerprint']==fingerprint(bad)
    assert json.loads(generator.candidates.read(pid,jid,cp['author']))==bad
    assert cp['diagnostics'][-1]['code']=='MOTION_PATCH_FIELD' and not found
    assert not r.projects.read(pid)['assets']
