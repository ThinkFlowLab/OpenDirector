"""Step 5A: native-scene geometry, frame identity and durable dependencies."""
from copy import deepcopy
from uuid import uuid4

import pytest
from opendirector_contracts import ContractCatalog, ContractError
from opendirector_backend.modules.projects.records import ProjectView
from opendirector_backend.modules.timeline.rules import (
    FRAME, TICKS, fit_motion, motion_frame, reconcile_output, validate_motion_transform,
)
from opendirector_backend.modules.timeline.storage import timeline_dependencies, timeline_duration
from opendirector_backend.modules.timeline.plan import compile_plan
from .test_timeline_rules import timeline
from .test_timeline_plan import fixture


def motion_clip():
    identity = str(uuid4())
    asset = {'id': identity, 'kind': 'motion', 'fingerprint': 'sha256:' + '1'*64,
             'metadata': {'width': 1280, 'height': 720, 'duration': {'ticks': 8*TICKS, 'ticksPerSecond': TICKS}}}
    clip = {'id': str(uuid4()), 'asset': {'assetId': identity, 'kind': 'motion', 'fingerprint': asset['fingerprint']},
            'start': 2*TICKS, 'sourceIn': TICKS, 'sourceOut': 5*TICKS,
            'transform': {'x': -12.5, 'y': 2.25, 'scale': .75}}
    return clip, asset


def test_motion_span_dependencies_and_unique_track_identity():
    doc = timeline(); clip, asset = motion_clip()
    doc['data']['motionTrack']['clips'] = [clip]
    view = ProjectView({'assets': [asset]})
    assert timeline_duration(doc, view) == 6*TICKS
    assert next(timeline_dependencies(doc, view)).asset == clip['asset']
    doc['data']['motionTrack']['clips'].append({**deepcopy(clip), 'id': str(uuid4()), 'start': 6*TICKS})
    assert timeline_duration(doc, view) == 10*TICKS
    doc['data']['motionTrack']['clips'][1]['start'] -= FRAME
    with pytest.raises(ContractError, match='MOTION_TRACK_OVERLAP'): timeline_duration(doc, view)
    doc['data']['motionTrack']['clips'].pop()
    doc['data']['motionTrack']['id'] = doc['data']['visualTrack']['id']
    with pytest.raises(ContractError, match='DUPLICATE_TRACK_ID'): timeline_duration(doc, view)


@pytest.mark.parametrize('key,value,code', [('start', 1, 'TIMELINE_TIME_ALIGNMENT'),
    ('sourceIn', FRAME+1, 'TIMELINE_TIME_ALIGNMENT'), ('sourceOut', 9*TICKS, 'SOURCE_OUT_OF_BOUNDS'),
    ('sourceOut', TICKS, 'SOURCE_OUT_OF_BOUNDS')])
def test_invalid_motion_time_never_persists(key, value, code):
    doc = timeline(); clip, asset = motion_clip(); clip[key] = value
    doc['data']['motionTrack']['clips'] = [clip]
    with pytest.raises(ContractError, match=code): timeline_duration(doc, ProjectView({'assets': [asset]}))


def test_local_frames_are_half_open_and_do_not_restart_at_picture_cuts():
    clip, _ = motion_clip()
    assert motion_frame(clip, clip['start']-FRAME) is None
    assert motion_frame(clip, 2*TICKS) == 30
    assert motion_frame(clip, 3*TICKS) == 60
    assert motion_frame(clip, 6*TICKS-FRAME) == 149
    assert motion_frame(clip, 6*TICKS) is None


@pytest.mark.parametrize('value', [float('nan'), float('inf'), True, -.01, 0, 100.01])
def test_nonfinite_or_out_of_range_transform(value):
    with pytest.raises(ContractError, match='TIMELINE_TRANSFORM_RANGE'):
        validate_motion_transform({'x': 0, 'y': 0, 'scale': value})


def test_once_only_output_initialization_and_full_scene_fit():
    doc = timeline()['data']; clip, asset = motion_clip(); assets = {asset['id']: asset}
    assert fit_motion(doc['output'], asset['metadata']) == {'x': 0, 'y': 0, 'scale': 1.5}
    assert fit_motion({'width': 720, 'height': 720}, asset['metadata']) == {'x': 0, 'y': 157.5, 'scale': .5625}
    doc['motionTrack']['clips'] = [clip]
    doc = reconcile_output(doc, assets)
    assert doc['output']['width'] == 1280 and doc['outputInitialized']
    asset['metadata'].update(width=720, height=1280)
    assert reconcile_output(doc, assets)['output'] == doc['output']
    picture = {'id': str(uuid4()), 'metadata': {'width': 1920, 'height': 1080}}
    assets[picture['id']] = picture
    doc['visualTrack']['clips'] = [{'asset': {'assetId': picture['id']}}]
    result = reconcile_output(doc, assets)
    assert result['output']['width'] == 1920
    assert result['motionTrack']['clips'][0]['transform'] == clip['transform']


def test_motion_content_and_transform_are_in_plan_fingerprint():
    doc, sub, assets = fixture(); clip, asset = motion_clip(); assets[asset['id']] = asset
    doc['data']['motionTrack']['clips'] = [clip]
    plan = compile_plan(doc, sub, assets)
    assert plan['motion'][0]['width'] == 1280 and plan['duration'] == 6*TICKS
    ContractCatalog.shared_builtin().validate('urn:opendirector:contracts:v1:canvas#/$defs/TimelinePlan', plan)
    clip['transform']['x'] += .25
    assert compile_plan(doc, sub, assets)['fingerprint'] != plan['fingerprint']
    missing = compile_plan(doc, sub, assets, availability={asset['id']: 'ASSET_DELETED'})
    assert not missing['motion'][0]['available'] and missing['issues'][0]['clipId'] == clip['id']


def test_current_contract_requires_motion_track_and_does_not_accept_legacy_shape():
    data = timeline()['data']; schema = 'urn:opendirector:contracts:v1:project#/$defs/TimelineData'
    catalog = ContractCatalog.shared_builtin(); catalog.validate(schema, data)
    del data['motionTrack']
    with pytest.raises(ContractError): catalog.validate(schema, data)
