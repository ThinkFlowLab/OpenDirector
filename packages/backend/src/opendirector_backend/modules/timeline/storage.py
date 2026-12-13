"""Timeline storage invariants; identical rules apply to UI, CLI and snapshots."""
from ..projects.records import Dependency, RecordAdapter, fixed_asset
from .rules import FRAME, SAMPLE, TICKS, media_span, motion_span, normalize_text, ticks, validate_motion_transform


def timeline_dependencies(record, view):
    data = record['data']
    for clip in data['visualTrack']['clips']:
        if 'asset' in clip:
            yield fixed_asset(clip['asset'], 'data.visualTrack/' + clip['id'])
    for track in data['audioTracks']:
        for clip in track['clips']:
            yield fixed_asset(clip['asset'], 'data.audioTracks/' + clip['id'])
    for clip in data['motionTrack']['clips']:
        yield fixed_asset(clip['asset'], 'data.motionTrack/' + clip['id'])
    for identity in data['subtitleDocumentIds']:
        yield Dependency('editorDocuments', identity, 'data.subtitleDocumentIds')


def timeline_duration(record, view):
    data = record['data']
    view.require(data['output']['frameRate'] == {'numerator': 30, 'denominator': 1},
                 'UNSUPPORTED_FRAME_RATE', '首期输出固定为 30 fps。')
    identities = set()
    def identity(value, code):
        view.require(value not in identities, code, value)
        identities.add(value)
    identity(data['visualTrack']['id'], 'DUPLICATE_TRACK_ID')
    visual_end = 0
    for clip in data['visualTrack']['clips']:
        identity(clip['id'], 'DUPLICATE_CLIP_ID')
        if clip['kind'] in ('image', 'color'):
            if clip['kind'] == 'image':
                view.require(clip['asset']['kind'] == 'image', 'TIMELINE_ASSET_KIND', clip['id'])
            visual_end += clip['durationFrames'] * FRAME
        else:
            view.require(clip['asset']['kind'] == 'video', 'TIMELINE_ASSET_KIND', clip['id'])
            asset = view.get('assets', clip['asset']['assetId'])
            visual_end += media_span(clip, asset['metadata'])
    duration = visual_end
    identity(data['motionTrack']['id'], 'DUPLICATE_TRACK_ID')
    end = 0
    for clip in sorted(data['motionTrack']['clips'], key=lambda c: (c['start'], c['id'])):
        identity(clip['id'], 'DUPLICATE_CLIP_ID')
        asset = view.get('assets', clip['asset']['assetId'])
        view.require(clip['asset']['kind'] == asset['kind'] == 'motion', 'TIMELINE_ASSET_KIND', clip['id'])
        view.require(clip['start'] >= end, 'MOTION_TRACK_OVERLAP', clip['id'])
        validate_motion_transform(clip['transform'])
        end = clip['start'] + motion_span(clip, asset['metadata'])
    duration = max(duration, end)
    for track in data['audioTracks']:
        identity(track['id'], 'DUPLICATE_TRACK_ID')
        end = 0
        for clip in sorted(track['clips'], key=lambda c: (c['start'], c['id'])):
            identity(clip['id'], 'DUPLICATE_CLIP_ID')
            asset = view.get('assets', clip['asset']['assetId'])
            view.require(asset['kind'] == 'audio' or asset['kind'] == 'video' and asset['metadata']['hasAudio'],
                         'AUDIO_STREAM_MISSING', clip['id'])
            view.require(clip['start'] >= end, 'AUDIO_TRACK_OVERLAP', clip['id'])
            end = clip['start'] + media_span(clip, asset['metadata'], audio=True)
            ticks(end)
        duration = max(duration, end)
    # Historical versions are self-contained media snapshots; never compare them
    # to today's mutable subtitle document. Frozen render inputs carry subtitles.
    if 'revision' in record:
        for identity in data['subtitleDocumentIds']:
            doc = view.get('editorDocuments', identity)
            duration = max(duration, max((c['end'] for c in doc['data']['cues']), default=0))
    ticks(duration)
    return ((duration + FRAME - 1) // FRAME) * FRAME


def validate_timeline(record, view):
    timeline_duration(record, view)
    data = record['data']
    view.require(len(data['subtitleDocumentIds']) <= 1, 'SUBTITLE_TRACK_LIMIT', record['id'])
    view.require(data['burnSubtitleDocumentId'] is None or data['burnSubtitleDocumentId'] in data['subtitleDocumentIds'],
                 'INVALID_SUBTITLE_SELECTION', record['id'])
    if 'revision' in record:
        for identity in data['subtitleDocumentIds']:
            document = view.get('editorDocuments', identity)
            view.require(document['kind'] == 'subtitle' and document['ownerNodeId'] == record['ownerNodeId'],
                         'SUBTITLE_OWNER_MISMATCH', record['id'])
            validate_subtitle(document, view)


def subtitle_dependencies(record, view):
    identity = record['data']['defaultStyle']['fontAssetId']
    if identity:
        yield Dependency('assets', identity, 'data.defaultStyle.fontAssetId')
    for cue in record['data']['cues']:
        if 'asset' in cue:
            yield fixed_asset(cue['asset'], 'data.cues/' + cue['id'])


def validate_subtitle(record, view):
    end = 0
    ids = set()
    for cue in record['data']['cues']:
        view.require(cue['id'] not in ids, 'DUPLICATE_SUBTITLE_ID', cue['id'])
        ids.add(cue['id'])
        view.require(end <= cue['start'] < cue['end'], 'INVALID_SUBTITLE_INTERVAL', cue['id'])
        view.require(cue['end'] - cue['start'] >= FRAME, 'TIMELINE_TOO_SHORT', cue['id'])
        normalize_text(cue['text'])
        if 'asset' in cue:
            view.require(cue['asset']['kind'] == 'text', 'TIMELINE_ASSET_KIND', cue['id'])
        end = ticks(cue['end'])


def document_adapters():
    return {'timeline': RecordAdapter(timeline_dependencies, validate_timeline),
            'subtitle': RecordAdapter(subtitle_dependencies, validate_subtitle)}


def validate_snapshot(record, view):
    config=record['configuration'];doc=config['document'];rows=record['resolvedInputs']
    view.require(record['targetNode']['kind']=='timeline' and doc['kind']=='timeline'
                 and doc['ownerNodeId']==record['targetNode']['nodeId'] and doc['projectId']==record['projectId'],
                 'TIMELINE_SNAPSHOT_OWNER',record['id'])
    clips=doc['data']['motionTrack']['clips'];sources=[r for r in rows if r['role']=='motion']
    view.require([c['asset'] for c in clips]==[r['asset'] for r in sources],
                 'TIMELINE_MOTION_SOURCE_MISMATCH',record['id'])
    view.require(all(r['metadata']['rendererVersion']==config['motionRendererVersion'] for r in sources)
                 and (config['motionFontFingerprint'] is not None)==bool(sources),
                 'TIMELINE_MOTION_RENDERER_MISMATCH',record['id'])
    expected={ref['assetId']:ref for row in sources for ref in row['metadata']['dependencies']}
    actual=[row['asset'] for row in rows if row['role']=='motion.resource']
    view.require(len(actual)==len(expected) and {ref['assetId']:ref for ref in actual}==expected,
                 'TIMELINE_MOTION_DEPENDENCIES',record['id'])
