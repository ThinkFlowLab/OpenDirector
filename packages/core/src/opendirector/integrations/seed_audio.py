"""Volcengine Ark Seed Audio 1.5 content generation."""

from opendirector.domain.rule_facts import SEED_AUDIO_MODEL_PREFIX as MODEL_PREFIX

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


def artifact_urls(value):
    """Artifact URLs in response order; the first one is the primary result."""
    audios = value['content']['audios']
    if not isinstance(audios, list) or not audios:
        raise ValueError('Seed Audio returned no audio artifact')
    urls = []
    for audio in audios:
        url = audio.get('url') if isinstance(audio, dict) else None
        if not isinstance(url, str) or not url:
            raise ValueError('Seed Audio artifact has no URL')
        urls.append(url)
    return tuple(urls)
