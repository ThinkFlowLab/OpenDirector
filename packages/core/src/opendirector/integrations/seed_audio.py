"""Volcengine Ark Seed Audio 1.5 content generation."""

from urllib.parse import urlsplit

from opendirector.domain.rule_facts import SEED_AUDIO_MODEL_PREFIX as MODEL_PREFIX

AUDIO_SUFFIXES = frozenset({'mp3', 'wav', 'm4a', 'ogg', 'flac'})
TEXT_SUFFIXES = frozenset({'srt', 'jsonl'})

def is_seed_audio(model_id):
    return isinstance(model_id, str) and model_id.startswith(MODEL_PREFIX)


def request_body(config, prompt, parameters, images=(), audios=()):
    """The whole outgoing request, derived from the accepted adapter parameters."""
    content = [{'type': 'text', 'text': prompt}]
    content.extend({'type': 'image_url', 'role': 'reference_image', 'image_url': {'url': image}} for image in images)
    content.extend({'type': 'audio_url', 'role': 'reference_audio', 'audio_url': {'url': audio}} for audio in audios)
    body = {'model': config['modelId'], 'content': content,
            'output_format': parameters.get('output_format') or 'mp3'}
    audio = {key: parameters[key] for key in
             ('sample_rate', 'speech_rate', 'loudness_rate', 'pitch_rate')
             if parameters.get(key) is not None}
    if audio:
        body['audio_config'] = audio
    return body


def dubbing_body(config, video_url, parameters, subtitle_url=None):
    """Dubbing replaces the audio track, so the request carries no text."""
    config_body = {'target_language': parameters['target_language']}
    if parameters.get('source_language'):
        config_body['source_language'] = parameters['source_language']
    if subtitle_url:
        config_body['custom_subtitle'] = {'url': subtitle_url}
    body = {'model': config['modelId'],
            'content': [{'type': 'video_url', 'role': 'dubbing_video',
                         'video_url': {'url': video_url}}],
            'dubbing_config': config_body,
            'include': ['video_url', 'subtitles.srt', 'subtitles.jsonl',
                        'subtitles_source.srt', 'subtitles_source.jsonl']}
    return body


def artifact_suffix(url, allowed, default):
    """The suffix a produced file carries, read from the URL the vendor returned."""
    suffix = urlsplit(url).path.rsplit('.', 1)[-1].lower()
    return suffix if suffix in allowed else default


def _tracks(entries, artifacts):
    counts = {}
    for entry in entries or []:
        url = entry.get('url') if isinstance(entry, dict) else None
        if not isinstance(url, str) or not url:
            raise ValueError('Seed Audio artifact has no URL')
        track = entry.get('type') if isinstance(entry.get('type'), str) and entry['type'] else 'composite'
        index = counts.get(track, 0)
        counts[track] = index + 1
        artifacts.append(('audio_track', url, artifact_suffix(url, AUDIO_SUFFIXES, 'mp3'), None,
                          f'{track}:{index}'))


def dubbing_artifacts(value):
    """The dubbed video, then every track and subtitle the same call produced."""
    content = value.get('content') or {}
    video = content.get('video_url')
    if not isinstance(video, str) or not video:
        raise ValueError('Seed Audio returned no dubbed video')
    artifacts = [('primary', video, artifact_suffix(video, {'mp4', 'mov', 'webm'}, 'mp4'), None, None)]
    _tracks(content.get('audios'), artifacts)
    for entry in content.get('subtitles') or []:
        url = entry.get('url') if isinstance(entry, dict) else None
        if not isinstance(url, str) or not url:
            raise ValueError('Seed Audio subtitle has no URL')
        scope = 'source' if str(entry.get('source') or entry.get('type') or '').lower() == 'source' else 'target'
        suffix = str(entry.get('format') or '').lower() or artifact_suffix(url, TEXT_SUFFIXES, 'srt')
        artifacts.append(('subtitle', url, suffix, f'{scope}_{suffix}', None))
    return tuple(artifacts)


def audio_artifacts(value):
    """Every generated track; the first one is the adopted output."""
    audios = (value.get('content') or {}).get('audios')
    if not isinstance(audios, list) or not audios:
        raise ValueError('Seed Audio returned no audio artifact')
    first = audios[0]
    url = first.get('url') if isinstance(first, dict) else None
    if not isinstance(url, str) or not url:
        raise ValueError('Seed Audio artifact has no URL')
    artifacts = [('primary', url, artifact_suffix(url, AUDIO_SUFFIXES, 'mp3'), None, None)]
    _tracks(audios[1:], artifacts)
    return tuple(artifacts)
