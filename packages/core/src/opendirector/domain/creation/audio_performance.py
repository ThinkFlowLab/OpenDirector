"""Selected dialogue and whole-shot performance intent."""
from uuid import UUID

from pydantic import Field

from .base import Contract
from opendirector.domain.projects import ProjectError


class AudioPerformance(Contract):
    sourceAssetId: UUID | None = Field(default=None, description='Connected source shot asset, fixed in the accepted job.')
    dialogueAssetId: UUID | None = Field(default=None, description='Connected approved dialogue asset, used as frozen target audio rather than a reference soundtrack.')
    speaker: str = Field(default='', max_length=500, description='Unambiguous visible speaker identification, including position and appearance.')
    listeners: str = Field(default='', max_length=2000, description='Other visible people and their silent reactions.')
    directions: str = Field(default='', max_length=4000, description='Whole-shot facial expressions, body language and scene performance directions.')


def performance_frame_count(seconds):
    count = round(seconds * 24)
    candidates = {value + (5 - value) % 17 for value in (count, max(1, count - 1))}
    frames = min(candidates, key=lambda value: abs(value / 24 - seconds))
    if abs(frames / 24 - seconds) > .05:
        raise ProjectError('原片时长不符合锁配音服务的帧数网格，请先明确对齐原片和配音时长。', 422,
                           code='audio_performance_grid')
    return frames


def validate_audio_performance(value, references, *, supported, mode, generate_audio, auto_duration):
    if not supported:
        raise ProjectError('当前服务未声明锁配音能力，请先配置 Pika 锁配音服务；普通音频参考不能替代。', 422,
                           code='audio_performance_unsupported')
    if mode != 'reference' or not generate_audio or auto_duration:
        raise ProjectError('配音驱动表演需使用素材参考模式、保留音频并关闭自动时长。', 422,
                           code='audio_performance_mode')
    if not value.speaker.strip() or not value.directions.strip():
        raise ProjectError('请明确指定说话人物，并填写整场演绎说明。', 422, code='audio_performance_directions')
    sources = [ref for ref in references if ref.asset.assetId == value.sourceAssetId
               and ref.asset.kind == 'video' and ref.role == 'reference' and ref.transmission == 'content']
    dialogue = [ref for ref in references if ref.asset.assetId == value.dialogueAssetId
                and ref.asset.kind == 'audio' and ref.role == 'reference' and ref.transmission == 'content']
    if len(sources) != 1 or len(dialogue) != 1 or len(references) != 2:
        raise ProjectError('请连接且只选择一个原视频和一段已确认配音；来源变化后需重新确认。', 422,
                           code='audio_performance_inputs')
    video, audio = sources[0].metadata, dialogue[0].metadata
    if (video.durationSeconds is None or audio.durationSeconds is None
            or not 4 <= video.durationSeconds <= 15 or abs(video.durationSeconds - audio.durationSeconds) > .05):
        raise ProjectError('首版需使用 4—15 秒且时长一致的镜头与配音，请先明确调整时长；不会自动截断或变速。', 422,
                           code='audio_performance_duration')
    performance_frame_count(video.durationSeconds)
    return sources[0], dialogue[0]


def performance_prompt(value, prompt):
    return '\n'.join(part for part in (
        prompt.strip(),
        'Re-perform the entire shot to the fixed supplied dialogue. Preserve every person\'s identity, face, hair, clothing, background and composition.',
        f'Only this person speaks, synchronized to the supplied speech: {value.speaker.strip()}',
        f'Other people remain silent and do not mouth the dialogue. Their reactions: {value.listeners.strip() or "natural attentive listening"}',
        f'Whole-shot performance directions: {value.directions.strip()}',
        'Coordinate facial expressions, body language and listener reactions. No added dialogue, subtitles or text.',
    ) if part)
