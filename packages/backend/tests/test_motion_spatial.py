from copy import deepcopy
import pytest
from opendirector_contracts import ContractCatalog, ContractError
from opendirector_backend.modules.motion.program import compile_program, read_source, SCHEMA
from opendirector_backend.modules.motion.spatial import POLICY
from tests.support.spatial_samples import sample, source, mesh, pose, camera
from .test_motion import runtime, new_node, edit, query, working_edit


@pytest.mark.parametrize('kind', ['parallax', 'orbit', 'points', 'shader'])
def test_spatial_formal_program_is_typed_and_policy_bound(kind):
    program = compile_program(sample(kind))
    ContractCatalog.shared_builtin().validate(SCHEMA+'CompiledProgram', program)
    ContractCatalog.shared_builtin().validate(SCHEMA+'SpatialPolicy', POLICY)
    assert program['spatialPolicy'] == POLICY


@pytest.mark.parametrize('mutation', [
    lambda c: c.append(('viewport', ['world', camera()])),
    lambda c: c.append(('object', ['world', 'card-0', mesh()])),
    lambda c: c.append(('object', ['world', 'bad', {**mesh(), 'parentId': 'missing'}])),
    lambda c: c.append(('object', ['world', 'bad', {**mesh(), 'parentId': 'card-0'}])),
    lambda c: c.append(('object', ['world', 'camera', mesh()])),
    lambda c: c.append(('object', ['world', 'bad', {**mesh(), 'script': 'fetch("remote")'}])),
    lambda c: c.append(('spatial', ['world', 'camera', 'rotation', [0, 0, 0], [1, 1, 1], 0, 30, 'linear'])),
    lambda c: c.append(('spatial', ['world', 'card-0', 'position', [0, 0], [1, 1], 0, 30, 'linear'])),
    lambda c: c.append(('spatial', ['world', 'camera', 'position', [0, 0, 1], [1, 0, 1], 0, 30, 'linear'])),
    lambda c: c.append(('rect', ['world', 0, 0, 10, 10, 0, '#ffffff'])),
    lambda c: c.append(('shadow', ['world', 0, 0, 0, '#000000'])),
])
def test_spatial_invalid_content_does_not_pass_literal_or_semantic_gate(mutation):
    bundle = sample();calls = read_source(bundle['source']);mutation(calls);bundle['source'] = source(calls)
    with pytest.raises(ContractError): compile_program(bundle)


@pytest.mark.parametrize('change', [
    {'position': [0, 0, 0], 'target': [0, 0, 0]},
    {'near': 100, 'far': 1}, {'up': [0, 0, 0]}, {'up': [0, 0, 1]},
])
def test_degenerate_camera_rejected(change):
    bundle = sample();calls = read_source(bundle['source']);calls[1][1][1].update(change);bundle['source'] = source(calls)
    with pytest.raises(ContractError, match='MOTION_SPATIAL_CAMERA'):compile_program(bundle)


def test_forward_internal_groups_valid_but_cycles_rejected():
    bundle = sample();calls = read_source(bundle['source'])
    calls.append(('object', ['world', 'parent', {'kind': 'group', 'parentId': None, 'pose': pose()}]))
    calls[3][1][2]['parentId'] = 'parent';bundle['source'] = source(calls);compile_program(bundle)
    calls[-1][1][2]['parentId'] = 'parent';bundle['source'] = source(calls)
    with pytest.raises(ContractError, match='MOTION_SPATIAL_PARENT'):compile_program(bundle)


def test_particles_allocation_budget_counts_multiple_systems():
    bundle = sample('shader');calls = read_source(bundle['source'])
    spec = next(a[2] for op, a in calls if op == 'object');spec['count'] = 8192
    calls.append(('object', ['world', 'second', deepcopy(spec)]));bundle['source'] = source(calls);compile_program(bundle)
    calls.append(('object', ['world', 'third', deepcopy(spec)]));bundle['source'] = source(calls)
    with pytest.raises(ContractError, match='MOTION_SPATIAL_BUDGET'):compile_program(bundle)


def test_active_viewport_budget_uses_half_open_intervals_and_public_group_clock():
    bundle=sample();base=deepcopy(bundle['scene']['layers'][0]);bundle['scene']['layers']=[]
    calls=[('background',['transparent'])]
    from opendirector_backend.modules.motion.program import FRAME
    for i in range(5):
        layer=deepcopy(base);layer.update(id=f'view-{i}',start=i*48*FRAME,sourceOut=48*FRAME)
        bundle['scene']['layers'].append(layer)
        calls.extend([('viewport',[layer['id'],camera()]),('object',[layer['id'],'card',mesh()])])
    bundle['source']=source(calls);compile_program(bundle)
    for layer in bundle['scene']['layers']:layer['start']=0
    with pytest.raises(ContractError,match='MOTION_SPATIAL_BUDGET'):compile_program(bundle)


def test_geometry_budget_counts_instances_before_gpu_allocation():
    bundle=sample();calls=read_source(bundle['source'])
    for i in range(24):
        spec=mesh('sphere');spec['geometry']['segments']=64
        calls.append(('object',['world',f'sphere-{i}',spec]))
    bundle['source']=source(calls);compile_program(bundle)
    calls.append(('object',['world','sphere-extra',deepcopy(spec)]));bundle['source']=source(calls)
    with pytest.raises(ContractError,match='MOTION_SPATIAL_BUDGET'):compile_program(bundle)


def test_spatial_content_requires_policy_but_cannot_supply_custom_glsl():
    bundle=sample('shader');bundle.pop('spatialPolicy')
    with pytest.raises(ContractError,match='MOTION_SPATIAL_POLICY'):compile_program(bundle)
    bundle=sample('shader');calls=read_source(bundle['source'])
    next(args[2] for op,args in calls if op=='object')['vertexShader']='void main(){for(;;){}}'
    bundle['source']=source(calls)
    with pytest.raises(ContractError):compile_program(bundle)


def test_camera_singularities_between_legal_endpoints_are_rejected_before_trial():
    bundle=sample();calls=read_source(bundle['source'])
    calls=[row for row in calls if row[0]!='spatial']
    calls.append(('spatial',['world','camera','position',[0,1,1],[0,1,-1],0,240,'linear']))
    bundle['source']=source(calls)
    with pytest.raises(ContractError,match='源帧 120'):compile_program(bundle)


def test_typed_source_arguments_reject_duplicates_and_nonfinite_values_are_repairable():
    from opendirector_backend.modules.motion.validation import REPAIRABLE
    bundle=sample();bundle['source']=bundle['source'].replace('"kind":"plane"','"kind":"mesh","kind":"plane"',1)
    with pytest.raises(ContractError,match='MOTION_SOURCE_ARGUMENT'):compile_program(bundle)
    bundle=sample();bundle['source']=bundle['source'].replace('"fov":45','"fov":NaN',1)
    with pytest.raises(ContractError) as failure:compile_program(bundle)
    assert failure.value.code in REPAIRABLE


def test_spatial_sources_preserved_in_working_edits_history_and_reopen(runtime):
    r = runtime;pid, nid = new_node(r);bundle = sample('orbit')
    edit(r, pid, nid, {'key': 'save', 'bundle': bundle})
    working_edit(r, pid, nid, {'key': 'transform', 'layerId': 'world', 'pose': {'x': 30, 'y': 20, 'scale': .8, 'rotation': 5}})
    working_edit(r, pid, nid, {'key': 'publish'});r.projects.close_all()
    saved = query(r, pid, 'motion.get', nodeId=nid)['bundle']
    assert saved['source'] == bundle['source'] and saved['scene']['layers'][0]['pose']['x'] == 30
