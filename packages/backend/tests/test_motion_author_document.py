"""Author contracts preserve editing clocks and every existing runtime capability."""
from copy import deepcopy
import json

import pytest

from opendirector_contracts import ContractError
from opendirector_backend.modules.motion.author_document import compile_author, project_author, FORMAT, FIELDS
from opendirector_backend.modules.motion.program import compile_program, read_source, FRAME, METHODS
from opendirector_backend.modules.motion.review_analysis import projector
from tests.support.motion_samples import sample
from tests.support.spatial_samples import sample as spatial_sample


def output(bundle):
    return {key: deepcopy(bundle['scene'][key]) for key in ['width', 'height', 'duration', 'ticksPerSecond', 'frameRate']}


def test_object_field_order_cannot_change_compilation_or_rebuilt_candidate_identity():
    import json,rfc8785
    original=sample('brand');author=project_author(original)
    frozen=json.loads(rfc8785.dumps(author))
    assert compile_author(author,output(original))==compile_author(frozen,output(original))


@pytest.mark.parametrize('kind', ['brand', 'chart', 'transition', 'parallax', 'orbit', 'points', 'shader'])
def test_existing_content_projects_and_compiles_without_losing_source_or_editing(kind):
    original = sample(kind) if kind in {'brand', 'chart', 'transition'} else spatial_sample(kind)
    before = deepcopy(original)
    author = project_author(original)
    compiled = compile_author(author, output(original), original['resources'].values())
    bundle = compiled['bundle']
    compile_program(bundle)
    assert original == before
    assert bundle['scene'] == original['scene'] and bundle['resources'] == original['resources']
    assert project_author(bundle) == author
    assert compiled == compile_author(author, output(original), original['resources'].values())
    # Grouped serialization may move unrelated layer calls; each layer's order is unchanged.
    for identity in ['background', *[row['id'] for row in original['scene']['layers']]]:
        select = lambda calls: [(op, a) for op, a in calls if (op == 'background' if identity == 'background' else op != 'background' and a[0] == identity)]
        assert select(read_source(bundle['source'])) == select(read_source(original['source']))
    a, b = projector(compile_program(original)), projector(compile_program(bundle))
    for frame in [0, 1, 31, 120, 239, 31, 0]:
        assert a(frame) == b(frame)


def test_plane_basic_material_and_layer_times_have_explicit_application_defaults():
    author = dict(format=FORMAT, background='transparent', layers=[dict(id='view', startFrame=30,
        durationFrames=60, content=[dict(op='viewport', camera=dict(projection='perspective', position=[0, 0, 10], target=[0, 0, 0])),
        dict(op='object', objectId='plane', spec=dict(kind='plane', geometry=dict(size=[3, 2]), material=dict(color='#ffffff')))])])
    result = compile_author(author, output(spatial_sample()))
    bundle = result['bundle'];compile_program(bundle)
    layer = bundle['scene']['layers'][0]
    assert [layer[k] // FRAME for k in ['start', 'sourceIn', 'sourceOut', 'sourceDuration']] == [30, 0, 60, 60]
    obj = next(a[2] for op, a in read_source(bundle['source']) if op == 'object')
    assert obj['geometry'] == dict(type='plane', size=[3, 2, 1], segments=32)
    assert obj['material']['type'] == 'basic' and obj['pose']['scale'] == 1
    assert result['normalizations'] and author['layers'][0]['content'][1]['spec']['geometry']['size'] == [3, 2]


def test_current_cropped_working_content_not_old_author_evidence_is_the_basis():
    original = sample('brand')
    row = next(v for v in original['scene']['layers'] if v['id'] == 'badge')
    row.update(start=45*FRAME, sourceIn=30*FRAME, sourceOut=150*FRAME)
    row['pose'].update(x=257, rotation=19, scale=.7)
    author = project_author(original)
    compiled = compile_author(author, output(original))['bundle']
    assert compiled['scene'] == original['scene']
    assert next(v for v in author['layers'] if v['id'] == 'badge')['sourceInFrame'] == 30


@pytest.mark.parametrize('change,code', [
    (lambda d: d['layers'].append(deepcopy(d['layers'][0])), 'MOTION_LAYER_ID'),
    (lambda d: d['layers'][0].update(parentId='missing'), 'MOTION_LAYER_PARENT'),
    (lambda d: d['layers'][0].update(parentId='group'), 'MOTION_LAYER_CYCLE'),
    (lambda d: d['layers'][0].update(startFrame=.5), 'SCHEMA_VALIDATION_FAILED'),
    (lambda d: d['layers'][0].update(startFrame=239, durationFrames=2), 'MOTION_TIME_RANGE'),
    (lambda d: d['layers'][0].update(sourceInFrame=10, sourceDurationFrames=240), 'MOTION_TIME_RANGE'),
    (lambda d: d.update(resources={'picture':'00000000-0000-4000-8000-000000000001'}), 'MOTION_RESOURCE_NOT_ALLOWED'),
    (lambda d: d['layers'][1]['content'].append(dict(op='fetch', url='https://example.invalid')), 'SCHEMA_VALIDATION_FAILED'),
])
def test_invalid_identity_time_and_unsupported_code_are_never_silently_fixed(change, code):
    doc = project_author(sample('brand'));change(doc)
    with pytest.raises(ContractError, match=code):
        compile_author(doc, output(sample('brand')))


def test_all_registered_executable_calls_have_an_author_mapping_and_strict_execution_remains():
    assert set(FIELDS) == set(METHODS) - {'background', 'link'}
    author = dict(format=FORMAT, background='transparent', layers=[dict(id='bad', content=[
        dict(op='rect', x=0, y=0, width=10, height=10, fill='#ffffff'),
        dict(op='tween', property='opacity', **{'from':0, 'to':1}, endFrame=241)])])
    bundle = compile_author(author, output(sample('brand')))['bundle']
    with pytest.raises(ContractError, match='MOTION_SOURCE_ARGUMENT'):
        compile_program(bundle)


def test_text_attributes_sequences_follow_and_sampled_effects_keep_their_semantics():
    from .test_motion_expressive import expressive
    from .test_motion_sequences import sequence_bundle
    from .test_motion_sampled_effects import bundle_for
    for original in [expressive(), sequence_bundle(), bundle_for('text'), bundle_for('noise')]:
        doc = project_author(original)
        bundle = compile_author(doc, output(original), original['resources'].values())['bundle']
        assert project_author(bundle) == doc
        before, after = compile_program(original), compile_program(bundle)
        for layer in original['scene']['layers']:
            select = lambda program: [c for c in program['calls'] if c['op'] != 'background' and c['args'][0] == layer['id']]
            # A group's stagger expands onto children before their declarations.
            # Preserve draw order; disjoint time segments may be serialized apart.
            assert [c for c in select(before) if c['op'] != 'tween'] == [c for c in select(after) if c['op'] != 'tween']
            key = lambda c: json.dumps(c, sort_keys=True)
            assert sorted((c for c in select(before) if c['op'] == 'tween'), key=key) == sorted((c for c in select(after) if c['op'] == 'tween'), key=key)
        a, b = projector(before), projector(after)
        for frame in [0, 29, 30, 59, 90, 119, 30, 0]:
            assert a(frame) == b(frame)
