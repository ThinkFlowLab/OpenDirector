import pytest

pytestmark = pytest.mark.cpu


def test_stream_scanner_separates_partial_shots_from_completed_timing():
    from types import SimpleNamespace

    from opendirector.application.creation.drama_stream_scanner import IncrementalStoryboardStreamScanner

    scanner = IncrementalStoryboardStreamScanner(SimpleNamespace(segments=[SimpleNamespace(segment_id='seg_001')]))
    partial = ('{"scenes":[{"shots":[{"durationMs":3736,"segmentIds":["seg_001"]},'
               '{"firstFrame":"The moon')
    preview = scanner.scan(partial)
    assert [shot['durationMs'] for shot in preview['latestShots']] == [3736]
    assert preview['coveredSegmentIndex'] == 1
    assert preview['streamingPreview']['visualText'] == 'The moon'
    complete = scanner.scan(partial + ' rises","durationMs":"2.964s"}]}]}')
    assert [shot['durationMs'] for shot in complete['latestShots']] == [3736, 2964]
    assert complete['streamingPreview'] is None
