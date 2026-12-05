"""Stable camera-move diagnostics and localized presentation."""
from typing import Literal
from opendirector.domain.language import wants_english_language
CameraMoveIssueCode = Literal['camera_move_conversion_precision', 'camera_move_review_stale', 'camera_move_review_required', 'camera_move_unsupported', 'camera_move_timing', 'camera_move_overlap', 'camera_move_geometry', 'camera_move_animation', 'camera_move_lens_animation', 'camera_move_seam']
CAMERA_MOVE_MESSAGES = {
    'camera_move_conversion_precision': ('无法在精度和关键帧数量限制内转换此运镜。请缩短运动范围后重试。', 'This movement exceeds conversion precision or key-count limits. Shorten its range and retry.'),
    'camera_move_review_stale': ('替换审查已过期。草稿已保留，请重新审查完整影响范围。', 'Replacement review is stale. Your draft is preserved; review the full impact again.'),
    'camera_move_review_required': ('请先审查并明确批准替换已有动画，或调整运镜范围。', 'Review and explicitly approve replacement of existing animation, or adjust the movement range.'),
    'camera_move_unsupported': ('运镜标识或算法版本不受支持，原工程保持不变。', 'Unsupported movement identity, preset or algorithm version; the original project is preserved.'),
    'camera_move_timing': ('运镜时间必须为有限的非负秒数，至少一帧，且不得超过主时间线。', 'Use finite nonnegative seconds, at least one frame, and keep the move inside the main timeline.'),
    'camera_move_overlap': ('同一相机的运镜不能重叠。', 'Camera moves on the same camera cannot overlap.'),
    'camera_move_geometry': ('滑动变焦需要光轴固定锚点、有符号位移、全程分离及 1–179° 联动视场角。请使用有效的运镜参数，使相机与目标全程分离；环绕需要固定中心、非零水平半径、方向和有效扫角。螺旋上升还需正高度。摇摄和俯仰需要有效转角、方向与非垂直视线；所有运镜全程（含终点保持）的上方向不得为零或与视线共线。滚转需要 −180–180° 转角及捕获的非零上方向；独立视线全程（含终点保持）须可证明安全。请调整上方向或简化位置和目标动画。', 'Dolly zoom requires an optical-axis fixed anchor, signed distance, separated full path and 1–179° coupled FOV. Use valid movement parameters and keep camera and target separated. Orbit requires a fixed center, nonzero horizontal radius, direction and valid sweep. Spiral rise also requires positive height. Pan/tilt requires a valid angle, direction and nonvertical sightline. Every movement requires a provably safe nonzero, noncollinear up-vector path; Roll requires an angle from −180 to 180 degrees and captured nonzero baselineUp; the independent view path including endpoint hold must be provably safe. Adjust up or simplify position/target animation.'),
    'camera_move_animation': ('预设控制的通道已有动画，包括跨区间插值和终点保持。请调整运镜范围，或审查并明确批准替换已披露的动画；未控制的通道仍可编辑。', 'Preset-controlled channel animation conflicts, including interpolation across the interval and endpoint hold. Adjust the movement range, or review and explicitly approve replacement of the disclosed animation; uncontrolled channels remain editable.'),
    'camera_move_lens_animation': ('已有视场角动画保持独立。保留采样的起始视场角，或在镜头通道中编辑动画。', 'Existing field-of-view animation remains independent. Keep the sampled starting FOV, or edit animation in the lens channel.'),
    'camera_move_seam': ('运镜接缝或手动动画的恢复锚点不连续。请查看接缝时间与通道，明确对齐所选运镜，或用关键帧另行创作过渡；不会自动修改相邻运镜和手动曲线。', 'A movement join or manual resumption anchor is discontinuous. Inspect the seam time and channel, explicitly align the selected recipe, or author a separate keyframe transition. Neighbors and manual curves are never changed automatically.'),
}
def camera_move_error_message(code, language):
    messages = CAMERA_MOVE_MESSAGES.get(code)
    return None if messages is None else messages[1 if wants_english_language(language) else 0]


def camera_move_conflict_message(message, identities):
    """Keep the presentation bounded; the receipt retains every identity."""
    tokens = list(identities)
    shown = []
    for token in tokens:
        candidate = message + ' [' + ', '.join([*shown, token]) + ', …]'
        if len(candidate) > 500:
            break
        shown.append(token)
    if not tokens:
        return message
    suffix = ', …' if len(shown) < len(tokens) else ''
    return message + ' [' + ', '.join(shown) + suffix + ']'
