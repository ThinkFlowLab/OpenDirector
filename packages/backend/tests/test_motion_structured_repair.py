"""Invalid typed arguments can be replaced without relaxing compilation."""
from copy import deepcopy
import json
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.motion.program import compile_program,read_source
from opendirector_backend.modules.motion.patching import apply_patch
from .test_motion_local_patch import patch_for
from .test_motion import runtime
from .test_motion_generation_recovery import configured,start,done,response
from .test_models import sse
from tests.support.spatial_samples import sample


def broken_plane():
    valid=sample('parallax');calls=read_source(valid['source'])
    at=next(i for i,(op,args) in enumerate(calls) if op=='object' and args[2]['kind']=='plane')
    fixed=deepcopy(calls[at][1]);bad=deepcopy(valid)
    calls[at][1][2]['geometry']['segments']=[8,8]
    bad['source']='export default function motion(api) {'+''.join('api.'+op+'('+','.join(json.dumps(v) for v in args)+');' for op,args in calls)+'}'
    return bad,at,fixed


def test_invalid_spatial_structure_is_readable_only_for_repair():
    bad,at,fixed=broken_plane()
    with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):read_source(bad['source'])
    with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):compile_program(bad)
    calls=read_source(bad['source'],validate_structures=False)
    assert calls[at][1][2]['geometry']['segments']==[8,8]
    result=apply_patch(bad,patch_for(bad,calls=[dict(index=at,call=dict(op='object',args=fixed))]))
    assert compile_program(result)['calls'] and bad!=result
    assert read_source(bad['source'],validate_structures=False)[at][1][2]['geometry']['segments']==[8,8]
    fixed[2]['geometry']['segments']=[8,8]
    with pytest.raises(ContractError):
        compile_program(apply_patch(bad,patch_for(bad,calls=[dict(index=at,call=dict(op='object',args=fixed))])))


def test_harness_uses_the_returned_structural_author_patch_once(runtime):
    from .motion_author_fixtures import author,canonical
    from opendirector_backend.modules.motion.generation_contract import fingerprint
    r=runtime;valid=canonical(sample('parallax'));bad=author(valid);seen=[]
    li,ci=next((i,j) for i,layer in enumerate(bad['layers']) for j,call in enumerate(layer['content']) if call['op']=='object' and call['spec']['kind']=='plane')
    geometry=bad['layers'][li]['content'][ci]['spec']['geometry'];segments=geometry['segments'];geometry['segments']=[8,8]
    patch=dict(format='motion.author.patch.v1',baseFingerprint=fingerprint(bad),changes=[dict(path=f'/layers/{li}/content/{ci}/spec/geometry/segments',value=segments)])
    def model(request):
        seen.append(json.loads(request.content))
        return response(bad) if len(seen)==1 else sse(json.dumps(patch))
    pid,nid,_,_,_,found=configured(r,model);job=done(r,pid,start(r,pid,nid))
    assert job['status']=='interrupted' and job['checkpoint']['motionGeneration']['evidence']['passed'],job
    assert len(seen)==2 and json.loads(found[0])==valid
    scope=json.loads(seen[1]['messages'][-1]['content'].split('\n',1)[1])
    assert scope['baseFingerprint']==fingerprint(bad) and scope['diagnostics'][0]['related']


@pytest.mark.parametrize('value',[float('nan'),float('inf'),10**100,[[[[[[[[[[[[[[[[[0]]]]]]]]]]]]]]]]]])
def test_repair_reader_still_rejects_unbounded_constants(value):
    source='export default function motion(api) {api.background("transparent");api.style("a",'+json.dumps(value)+');}'
    with pytest.raises(ContractError,match='MOTION_SOURCE_ARGUMENT'):
        read_source(source,validate_structures=False)
