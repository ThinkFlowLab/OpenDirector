"""Pure render-plan compilation shared by playback and formal local rendering."""
from copy import deepcopy
from hashlib import sha256
import rfc8785
from opendirector_contracts import ContractError
from .fonts import layout
from .rules import FRAME, TICKS, media_span, motion_span

VERSION = 'timeline-plan-v2'


def compile_plan(document, subtitle, assets, *, availability=None):
    data, sub = document['data'], subtitle['data']
    visual, motion, audio, cues, issues = [], [], [], [], []
    availability = availability or {}
    visual_end = 0
    def source(clip):
        asset = assets[clip['asset']['assetId']]
        reason = availability.get(asset['id'])
        if reason:
            issues.append({'code': reason, 'clipId': clip['id'], 'message': '素材已删除或暂时不可用。'})
        return asset, reason is None
    for clip in data['visualTrack']['clips']:
        if clip['kind'] == 'color':
            span = clip['durationFrames']*FRAME
            row = {'clipId': clip['id'], 'kind': 'color', 'color': clip['color'], 'start': visual_end, 'end': visual_end+span, 'available': True}
        else:
            asset, available = source(clip)
            span = clip['durationFrames']*FRAME if clip['kind'] == 'image' else media_span(clip, asset['metadata'])
            row = {'clipId': clip['id'], 'kind': clip['kind'], 'assetId': asset['id'], 'start': visual_end,
                   'end': visual_end+span, 'available': available, 'sourceIn': clip.get('sourceIn', 0),
                   'sourceOut': clip.get('sourceOut', 0), 'fit': 'contain'}
            if clip['kind'] == 'video' and asset['metadata']['hasAudio']:
                audio.append({'clipId': clip['id'], 'assetId': asset['id'], 'start': visual_end, 'end': visual_end+span,
                    'sourceIn': clip['sourceIn'], 'sourceOut': clip['sourceOut'], 'volume': clip['volume']*data['visualTrack'].get('volume', 1),
                    'muted': clip['muted'] or data['visualTrack'].get('muted', False), 'available': available, 'native': True})
        visual.append(row); visual_end += span
    for clip in sorted(data['motionTrack']['clips'], key=lambda c: (c['start'], c['id'])):
        asset, available = source(clip)
        span = motion_span(clip, asset['metadata'])
        motion.append({'clipId': clip['id'], 'assetId': asset['id'], 'fingerprint': asset['fingerprint'],
            'start': clip['start'], 'end': clip['start'] + span, 'sourceIn': clip['sourceIn'],
            'sourceOut': clip['sourceOut'], 'width': asset['metadata']['width'], 'height': asset['metadata']['height'],
            'transform': deepcopy(clip['transform']), 'available': available})
    for track in data['audioTracks']:
        for clip in track['clips']:
            asset, available = source(clip)
            span = media_span(clip, asset['metadata'], audio=True)
            audio.append({'clipId': clip['id'], 'assetId': asset['id'], 'start': clip['start'], 'end': clip['start']+span,
                'sourceIn': clip['sourceIn'], 'sourceOut': clip['sourceOut'], 'volume': clip['volume']*track.get('volume', 1),
                'muted': clip['muted'] or track['muted'], 'available': available, 'native': False})
    for cue in sub['cues']:
        if 'asset' in cue: _, available = source(cue)
        else: available = True
        try: formatted = layout(cue['text'], data['output'], sub['defaultStyle'])
        except ContractError as error:
            issues.append({'code': error.code, 'clipId': cue['id'], 'message': error.message})
            formatted = {'text': cue['text'], 'fontSize': sub['defaultStyle']['fontSize'], 'margin': sub['defaultStyle']['margin'],
                         'outline': sub['defaultStyle']['outline'], 'fontFingerprint': sub['defaultStyle']['fontFingerprint'],
                         'fontFamily': sub['defaultStyle']['fontFamily']}
        cues.append({'clipId': cue['id'], 'start': cue['start'], 'end': cue['end'], 'available': available, **formatted})
    end = max([visual_end, *[m['end'] for m in motion], *[a['end'] for a in audio], *[c['end'] for c in cues]])
    duration = ((end+FRAME-1)//FRAME)*FRAME
    semantic = {'version': VERSION, 'ticksPerSecond': TICKS, 'output': data['output'], 'duration': duration,
                'visualEnd': visual_end, 'visual': visual, 'motion': motion, 'audio': audio, 'subtitles': cues}
    # UI selection, names, undo book marks and monitor volume are excluded.
    digest = 'sha256:'+sha256(rfc8785.dumps(semantic)).hexdigest()
    return {**deepcopy(semantic), 'fingerprint': digest, 'issues': issues}
