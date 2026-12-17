"""Stable Director Stage Storyboard diagnostics shared by business and presentation boundaries.

Every Storyboard rejection carries one code from this catalog. The write boundary
raises the Chinese copy for CLI and Agent traces; the HTTP boundary selects the
caller's language from the same code, so wording never becomes business identity
and one message never carries two languages.
"""
from typing import Literal

from opendirector.domain.language import wants_english_language

StoryboardIssueCode = Literal[
    'storyboard_leading_gap',
    'storyboard_internal_gap',
    'storyboard_overlap',
    'storyboard_exceeds_duration',
    'storyboard_duration_invalid',
    'storyboard_camera_unknown',
    'storyboard_block_invalid',
    'storyboard_block_exists',
    'storyboard_exhausted',
    'storyboard_order_invalid',
    'storyboard_block_unknown',
    'director_camera_unknown',
    'director_camera_required',
]

# Display copy is selected by code; business identity never depends on wording.
STORYBOARD_MESSAGES = {
    'director_camera_unknown': (
        '要删除的机位不存在。',
        'The camera to delete could not be found.',
    ),
    'director_camera_required': (
        '至少保留一个机位。',
        'Keep at least one camera.',
    ),
    'storyboard_leading_gap': (
        '分镜必须从 0 秒开始，第一个分镜块之前不能留空。',
        'The Storyboard must start at 0; the first block cannot begin later.',
    ),
    'storyboard_internal_gap': (
        '分镜块之间不能留有空隙，请让每个分镜块从前一个分镜块结束的位置开始。',
        'Storyboard blocks cannot leave gaps; start each block where the previous one ends.',
    ),
    'storyboard_overlap': (
        '分镜块之间不能重叠，请让每个分镜块从前一个分镜块结束的位置开始。',
        'Storyboard blocks cannot overlap; start each block where the previous one ends.',
    ),
    'storyboard_exceeds_duration': (
        '分镜的结束时间不能超过主时间轴时长，请缩短分镜块或延长主时间轴。',
        'The Storyboard cannot end after the main timeline; shorten the blocks or lengthen the main timeline.',
    ),
    'storyboard_duration_invalid': (
        '每个分镜块的时长都必须大于 0，请延长该分镜块。',
        'Every Storyboard block needs a duration greater than 0; lengthen this block.',
    ),
    'storyboard_camera_unknown': (
        '分镜块引用的机位不存在，请选择已有机位。',
        'A Storyboard block references a camera that does not exist; choose an existing camera.',
    ),
    'storyboard_block_invalid': (
        '分镜块标识不能为空。',
        'A Storyboard block needs a non-empty identity.',
    ),
    'storyboard_block_exists': (
        '该分镜块标识已被使用，请换一个标识。',
        'This Storyboard block identity is already in use; choose another one.',
    ),
    'storyboard_block_unknown': (
        '要编辑的分镜块不存在。',
        'The Storyboard block to edit could not be found.',
    ),
    'storyboard_order_invalid': (
        '请在目标顺序中为每个分镜块提供且仅提供一个标识。',
        'Include each Storyboard block ID exactly once in the desired order.',
    ),
    'storyboard_exhausted': (
        '主时间轴已没有可用时长，无法再添加分镜块。',
        'No main-timeline time remains for another Storyboard block.',
    ),
}


def storyboard_error_message(code: str, language: str | None) -> str | None:
    messages = STORYBOARD_MESSAGES.get(code)
    if messages is None:
        return None
    # One decision for the whole HTTP boundary: `zh*` is Chinese, anything else English.
    return messages[1 if wants_english_language(language) else 0]
