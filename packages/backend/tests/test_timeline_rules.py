from copy import deepcopy
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.projects.records import ProjectView
from opendirector_backend.modules.timeline.rules import (
    FRAME, SAMPLE, TICKS, default_output, edit_interval, normalize_text,
    output_size, reconcile_output, validate_source,
)
from opendirector_backend.modules.timeline.storage import timeline_duration, validate_timeline


def timeline():
    return {'id': str(uuid4()), 'ownerNodeId': str(uuid4()), 'revision': 1,
            'data': {'ticksPerSecond': TICKS, 'output': default_output(), 'outputInitialized': False,
                     'motionTrack': {'id': str(uuid4()), 'clips': []},
                     'visualTrack': {'id': str(uuid4()), 'clips': []}, 'audioTracks': [],
                     'subtitleDocumentIds': [], 'burnSubtitleDocumentId': None}}


def test_duration_uses_audio_and_subtitles_and_supports_black_only():
    doc = timeline()
    doc['data']['visualTrack']['clips'] = [{'id': 'image', 'kind': 'image', 'asset': {'kind': 'image'}, 'durationFrames': 240}]
    doc['data']['audioTracks'] = [{'id': 'voice', 'clips': [{'id': 'audio', 'asset': {'assetId': 'a'}, 'sourceIn': 0,
        'sourceOut': 12*TICKS, 'start': 0}]}]
    sub = {'id': 's', 'kind': 'subtitle', 'ownerNodeId': doc['ownerNodeId'], 'data': {'cues': [{'id': 'c', 'text': '尾部字幕', 'start': 12*TICKS, 'end': 15*TICKS}]}}
    doc['data']['subtitleDocumentIds'] = ['s']
    doc['data']['burnSubtitleDocumentId'] = 's'
    view = ProjectView({'assets': [{'id': 'a', 'kind': 'audio', 'metadata': {'duration': {'ticks': 12, 'ticksPerSecond': 1}}}], 'editorDocuments': [sub]})
    validate_timeline(doc, view)
    assert timeline_duration(doc, view) == 15*TICKS
    doc['data']['visualTrack']['clips'] = []
    assert timeline_duration(doc, view) == 15*TICKS
    doc['data']['subtitleDocumentIds'] = []
    assert timeline_duration(doc, view) == 12*TICKS
    doc['data']['audioTracks'] = []
    assert timeline_duration(doc, view) == 0


def test_historical_timeline_does_not_read_current_subtitles():
    doc = timeline(); doc.pop('revision')
    doc['data']['subtitleDocumentIds'] = ['deleted-document']
    assert timeline_duration(doc, ProjectView({})) == 0


@pytest.mark.parametrize('text,expected', [('a'*60, 'a'*60), ('e\u0301'*60, 'é'*60), ('👨‍👩‍👧‍👦'*60, '👨‍👩‍👧‍👦'*60), ('甲\r\n乙', '甲\n乙'), ('🇨🇳'*60, '🇨🇳'*60)])
def test_visible_character_count(text, expected):
    assert normalize_text(text) == expected


@pytest.mark.parametrize('text,code', [(' '*60, 'SUBTITLE_EMPTY'), ('a'*61, 'SUBTITLE_TOO_LONG'), ('a'*60+' ', 'SUBTITLE_TOO_LONG'), ('甲\n乙\n丙', 'SUBTITLE_LAYOUT_OVERFLOW'), ('甲\t乙', 'SUBTITLE_INVALID_TEXT')])
def test_invalid_subtitle_text(text, code):
    with pytest.raises(ContractError, match=code): normalize_text(text)


@pytest.mark.parametrize('kind', ['image', 'text'])
def test_image_and_subtitle_split_forbidden(kind):
    with pytest.raises(ContractError, match='TIMELINE_SPLIT_UNSUPPORTED'):
        edit_interval(kind, 0, 3*TICKS, FRAME, 'split')
    assert edit_interval(kind, 0, 3*TICKS, FRAME, 'trim_left') == (FRAME, 3*TICKS-FRAME)


@pytest.mark.parametrize('position', [0, 3*TICKS, 4*TICKS])
def test_boundaries_not_editable(position):
    with pytest.raises(ContractError, match='PLAYHEAD_OUTSIDE_CLIP'):
        edit_interval('video', 0, 3*TICKS, position, 'split')


def test_sample_and_frame_alignment():
    assert edit_interval('audio', 0, 2*SAMPLE, SAMPLE, 'split') == (SAMPLE, SAMPLE)
    assert edit_interval('video', 0, 2*FRAME, FRAME, 'split') == (FRAME, FRAME)
    with pytest.raises(ContractError, match='TIMELINE_TIME_ALIGNMENT'):
        edit_interval('video', 0, 2*FRAME, 1, 'split')


def test_output_rotation_sar_limits_and_succession():
    assert output_size({'width': 1920, 'height': 1080, 'displayAspectRatio': {'numerator': 9, 'denominator': 16}}) == {'width': 1080, 'height': 1920}
    assert output_size({'width': 720, 'height': 576, 'displayAspectRatio': {'numerator': 4, 'denominator': 3}}) == {'width': 768, 'height': 576}
    assert output_size({'width': 301, 'height': 299}) == {'width': 302, 'height': 300}
    with pytest.raises(ContractError, match='TIMELINE_OUTPUT_UNSUPPORTED'): output_size({'width': 9000, 'height': 9000})
    doc = timeline()['data']; doc['visualTrack']['clips'] = [{'asset': {'assetId': 'a'}}, {'asset': {'assetId': 'b'}}]
    assets = {'a': {'metadata': {'width': 1920, 'height': 1080}}, 'b': {'metadata': {'width': 1080, 'height': 1920}}}
    assert reconcile_output(doc, assets)['output']['width'] == 1920
    doc['visualTrack']['clips'].pop(0)
    doc = reconcile_output(doc, assets)
    assert doc['output']['width'] == 1080
    doc['visualTrack']['clips'] = []
    assert reconcile_output(doc, assets)['output']['width'] == 1080


def test_timeline_never_a_source():
    with pytest.raises(ContractError, match='TIMELINE_SOURCE_KIND'):
        validate_source({'kind': 'timeline'}, {'kind': 'video'})
    with pytest.raises(ContractError, match='TIMELINE_SOURCE_UNAVAILABLE'):
        validate_source({'kind': 'image'}, None)


def test_audio_overlap_and_cross_track_allowed():
    doc = timeline(); asset = {'id': 'a', 'kind': 'audio', 'metadata': {'duration': {'ticks': 1, 'ticksPerSecond': 1}}}
    clip = {'id': 'a1', 'asset': {'assetId': 'a'}, 'sourceIn': 0, 'sourceOut': TICKS, 'start': 0}
    doc['data']['audioTracks'] = [{'id': 'track1', 'clips': [clip]}, {'id': 'track2', 'clips': [{**clip, 'id': 'a2'}]}]
    view = ProjectView({'assets': [asset]})
    assert timeline_duration(doc, view) == TICKS
    doc['data']['audioTracks'][0]['clips'].append({**clip, 'id': 'a3'})
    with pytest.raises(ContractError, match='AUDIO_TRACK_OVERLAP'): timeline_duration(doc, view)
