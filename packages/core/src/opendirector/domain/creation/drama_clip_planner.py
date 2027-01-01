"""Stage 3 · Deterministic Capability-Driven Clip Planner.

Pure capability profile extractor and deterministic multi-shot clip packer:
`(Storyboard, VideoCapabilityProfile) -> tuple[ClipPlan, ...]`.

Zero model-name, provider, protocol, URL, or `self_hosted` branches:
- Long-clip models (`maxDurationMs >= 10000`) pack 2–5 continuous fine-grained
  sub-shots into cohesive ~10–15s Multi-Shot Clips while splitting cleanly on
  scene changes, temporal jumps, duration overflow, sub-shot cap (`<= 5`),
  distinct reference-entity overflow (`> maxReferenceImages`), or creator-unpacked
  shots.
- Short-clip models (`maxDurationMs <= 6000`) automatically degrade to 1-shot-per-clip
  through the exact same planner.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence, Set as AbstractSet
import re
from typing import Any, Literal

from pydantic import Field

from .base import Contract, Identifier, PositiveInt
from .drama_registry import compute_compile_clip_duration_ms, strip_at_prefix, visible_shot_assets
from .drama_script import (
    SINGLE_SHOT_MAX_MS,
    L3Segment,
    Shot,
    Storyboard,
    collect_shot_referenced_asset_keys,
    dominant_subject_key,
    effective_shot_key,
    framing_scale_rank,
    infer_shot_tension_intensity,
    is_reaction_lead_in,
    resolve_shot_frame_presence,
)

_TEMPORAL_JUMP_RE = re.compile(
    r'(?:次日|第二天|三天后|数日后|一周后|一个月后|多年后|几小时后|半小时后|午夜十二点后|闪回|回忆中|梦境中|'
    r'next\s+day|hours\s+later|days\s+later|years\s+later|weeks\s+later|flashback|meanwhile|the\s+following\s+morning)',
    re.IGNORECASE,
)


def is_direct_reference_video_rules(video_rules: dict | None) -> bool:
    """Return True when `video_rules` supports multi-image reference video generation without a mandatory `first_frame` slot."""
    if not video_rules:
        return False
    allowed = video_rules.get('allowedKinds') or ()
    if 'image' not in allowed or int(video_rules.get('maxImages', 0) or 0) <= 0:
        return False
    frame_roles = video_rules.get('frameRoles')
    video_modes = video_rules.get('videoModes') or ()
    frameless = (frame_roles is not None and len(frame_roles) == 0) or (
        bool(video_modes) and 'first_frame' not in video_modes
    )
    native_reference = (
        'reference' in video_modes and int(video_rules.get('maxImages', 0)) > 1
        and 'audio' in allowed and True in (video_rules.get('generateAudioOptions') or ())
        and video_rules.get('audioReferenceStandalone') is True
    )
    return native_reference or bool(frameless and (not video_modes or 'reference' in video_modes))


class VideoCapabilityProfile(Contract):
    """Normalized model-agnostic video capability envelope."""

    minDurationMs: int = Field(default=4000, ge=1000, le=30000, description='Minimum clip duration in milliseconds.')
    maxDurationMs: int = Field(default=15000, ge=1000, le=60000, description='Maximum clip duration in milliseconds.')
    targetPackWindowMs: int = Field(default=15000, ge=1000, le=60000, description='Soft upper packing window in milliseconds.')
    supportedDurationsSec: tuple[float, ...] = Field(default=(), description='Discrete supported durations in seconds.')
    durationBoundsFeasible: bool = Field(
        default=True,
        exclude_if=lambda value: value,
        description='False when declared provider duration bounds and requested style duration bounds are disjoint.',
    )
    maxReferenceImages: int | None = Field(default=None, ge=0, description='Maximum reference images accepted per clip.')
    directReferenceVideo: bool = Field(default=False, description='True when multi-image reference video works without first_frame.')
    aspectRatios: tuple[str, ...] = Field(default=(), description='Supported output aspect ratios.')


def extract_video_capability_profile(
    video_rules: dict | None,
    image_rules: dict | None = None,
    *,
    style_min_ms: int | None = None,
    style_max_ms: int | None = None,
    style_max_refs: int | None = None,
    use_first_frame: bool = False,
) -> VideoCapabilityProfile:
    """Derive `VideoCapabilityProfile` strictly from declared `video_rules` / `image_rules` capabilities."""
    supported_durs: list[float] = []
    vcaps = None
    if isinstance(video_rules, dict):
        vcaps = video_rules.get('videoCapabilities')
        if isinstance(vcaps, dict):
            for out in vcaps.get('outputs') or ():
                if isinstance(out, dict):
                    for d in out.get('durations') or ():
                        if isinstance(d, (int, float)) and float(d) >= 1.0:
                            supported_durs.append(float(d))
            for d in vcaps.get('durations') or ():
                if isinstance(d, (int, float)) and float(d) >= 1.0:
                    supported_durs.append(float(d))
        for d in video_rules.get('durations') or ():
            if isinstance(d, (int, float)) and float(d) >= 1.0:
                supported_durs.append(float(d))

    if style_min_ms is not None and style_max_ms is not None and style_min_ms > style_max_ms:
        raise ValueError(f'Inverted style clip duration bounds: {style_min_ms} > {style_max_ms}')

    bounds_feasible = True
    dedup_durs = tuple(sorted(set(supported_durs)))
    if dedup_durs:
        filtered_durs = tuple(
            sec for sec in dedup_durs
            if (style_min_ms is None or round(sec * 1000) >= style_min_ms)
            and (style_max_ms is None or round(sec * 1000) <= style_max_ms)
        )
        if filtered_durs:
            dedup_durs = filtered_durs
            min_ms = max(1000, int(round(dedup_durs[0] * 1000)))
            max_ms = max(min_ms, int(round(dedup_durs[-1] * 1000)))
        else:
            bounds_feasible = False
            raw_tier_min = max(1000, int(round(dedup_durs[0] * 1000)))
            raw_tier_max = max(raw_tier_min, int(round(dedup_durs[-1] * 1000)))
            eff_max = style_max_ms if style_max_ms is not None else max(raw_tier_max, style_min_ms or raw_tier_max)
            eff_min = style_min_ms if style_min_ms is not None else min(raw_tier_min, eff_max)
            min_ms = max(1000, eff_min)
            max_ms = max(min_ms, eff_max)
    else:
        bounds = {**(vcaps if isinstance(vcaps, dict) else {}), **(video_rules or {})}
        raw_min = bounds.get('minDurationSeconds')
        raw_max = bounds.get('maxDurationSeconds')
        declared_min = round(raw_min * 1000) if isinstance(raw_min, (int, float)) else None
        declared_max = round(raw_max * 1000) if isinstance(raw_max, (int, float)) else None
        if declared_min is not None and declared_max is not None and declared_min > declared_max:
            raise ValueError(f'Inverted provider clip duration bounds: {declared_min} > {declared_max}')
        prov_min = max(1000, declared_min) if declared_min is not None else None
        prov_max = max(1000, declared_max) if declared_max is not None else None
        min_candidates = [x for x in (prov_min, style_min_ms) if x is not None]
        max_candidates = [x for x in (prov_max, style_max_ms) if x is not None]
        eff_max = min(max_candidates) if max_candidates else max(15000, max(min_candidates) if min_candidates else 4000)
        eff_min = max(min_candidates) if min_candidates else min(4000, eff_max)
        if eff_min <= eff_max:
            min_ms = max(1000, eff_min)
            max_ms = max(min_ms, eff_max)
        else:
            bounds_feasible = False
            hard_max = prov_max if prov_max is not None else max(15000, prov_min or 4000)
            hard_min = prov_min if prov_min is not None else min(4000, hard_max)
            min_ms = max(1000, min(hard_min, hard_max))
            max_ms = max(min_ms, hard_max)

    direct_video = is_direct_reference_video_rules(video_rules)
    max_refs = style_max_refs
    if direct_video and not use_first_frame and isinstance(video_rules, dict):
        allowed = video_rules.get('allowedKinds') or ()
        max_refs = max(0, int(video_rules.get('maxImages', 0) or 0)) if 'image' in allowed else 0
    elif isinstance(image_rules, dict):
        allowed = image_rules.get('allowedKinds') or ()
        max_refs = max(0, int(image_rules.get('maxImages', 0) or 0)) if 'image' in allowed else 0
    elif isinstance(video_rules, dict) and 'image' in (video_rules.get('allowedKinds') or ()):
        max_refs = max(0, int(video_rules.get('maxImages', 0) or 0))

    if style_max_refs is not None and max_refs is not None:
        max_refs = min(max_refs, style_max_refs)

    aspect_ratios = (
        tuple(str(r) for r in (video_rules.get('aspectRatios') or ()) if isinstance(r, str))
        if isinstance(video_rules, dict)
        else ()
    )
    target_pack_ms = min(max_ms, 15000) if max_ms >= 10000 else max_ms
    return VideoCapabilityProfile(
        minDurationMs=min_ms,
        maxDurationMs=max_ms,
        targetPackWindowMs=target_pack_ms,
        supportedDurationsSec=dedup_durs,
        durationBoundsFeasible=bounds_feasible,
        maxReferenceImages=max_refs,
        directReferenceVideo=direct_video,
        aspectRatios=aspect_ratios,
    )


class ClipPlan(Contract):
    """Canonical Stage 3 packed video clip unit (1..5 fine-grained sub-shots)."""

    clipIndex: PositiveInt = Field(description='One-based clip index across the episode.')
    clipKey: Identifier = Field(description='Primary clip workflow key (first sub-shot key for continuity).')
    clipLabel: str = Field(description='Human-readable shot or range label such as 1-1-01 or 1-1-01~03.')
    sceneIndex: PositiveInt = Field(description='One-based parent scene index.')
    sceneId: str = Field(description='Parent scene ID such as 1-1.')
    sceneTitle: str = Field(description='Parent scene heading.')
    shots: tuple[Shot, ...] = Field(min_length=1, description='Ordered fine-grained sub-shots inside this clip.')
    subShotKeys: tuple[str, ...] = Field(min_length=1, description='Effective shot keys of all sub-shots in order.')
    subShotNumbers: tuple[str, ...] = Field(min_length=1, description='Shot numbers of all sub-shots in order.')
    durationMs: PositiveInt = Field(description='Total editing duration in milliseconds across sub-shots.')
    compileClipDurationMs: PositiveInt = Field(description='Model clip generation duration in milliseconds.')
    participatingEntityKeys: tuple[str, ...] = Field(
        default=(),
        description='Strictly ONLY the character/scene/prop keys participating in this clip.',
    )
    attachedReferenceKeys: tuple[str, ...] = Field(
        default=(),
        description='Anchor entity keys wired as reference images to this clip node (<= maxReferenceImages).',
    )
    droppedReferenceKeys: tuple[str, ...] = Field(
        default=(),
        description='Anchor entity keys omitted due to maxReferenceImages cap (disambiguated in text).',
    )
    unattachedEntityKeys: tuple[str, ...] = Field(
        default=(),
        description='Participating entities without an attached reference image on this clip.',
    )
    inFrameCharacterKeys: tuple[str, ...] = Field(
        default=(),
        description='Characters visibly in-frame at clip opening.',
    )
    offFrameCharacterKeys: tuple[str, ...] = Field(
        default=(),
        description='Participating characters starting off-frame (off-screen voice or later entry).',
    )
    peakTensionIntensity: int = Field(
        default=6,
        ge=1,
        le=10,
        description='Peak tensionIntensity (1..10) across sub-shots in this clip.',
    )
    softTargetDurationMs: PositiveInt = Field(
        default=12000,
        description='Intensity-driven soft target duration in milliseconds used when packing.',
    )
    isPackedMultiShot: bool = Field(default=False, description='True when packing >= 2 fine-grained sub-shots.')
    feasible: bool = Field(
        default=True,
        description='False when the clip exceeds model duration bounds or has no legal duration tier.',
    )
    exceedsMaxDuration: bool = Field(
        default=False,
        exclude_if=lambda value: not value,
        description='True when clip editing duration exceeds model maxDurationMs.',
    )
    infeasibleReason: Literal['duration_exceeds_max', 'no_supported_duration_tier'] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Explicit infeasibility code when the clip cannot satisfy model duration constraints.',
    )


def is_unbroken_speech_continuation(prev_shot: Shot, next_shot: Shot) -> bool:
    """Return True when `next_shot` continues an unbroken spoken turn from `prev_shot`
    by the same speaker (MUST NEVER be severed across two independent video clips!).
    """
    prev_ds = getattr(prev_shot, 'dialogueSpec', None)
    next_ds = getattr(next_shot, 'dialogueSpec', None)
    prev_line = (
        (prev_ds.line if prev_ds is not None and prev_ds.line else getattr(prev_shot, 'dialogue', None)) or ''
    ).strip()
    next_line = (
        (next_ds.line if next_ds is not None and next_ds.line else getattr(next_shot, 'dialogue', None)) or ''
    ).strip()
    if not prev_line or not next_line:
        return False
    prev_sp = strip_at_prefix(
        (prev_ds.speakerRef if prev_ds is not None and prev_ds.speakerRef else getattr(prev_shot, 'speakerKey', None)) or ''
    )
    next_sp = strip_at_prefix(
        (next_ds.speakerRef if next_ds is not None and next_ds.speakerRef else getattr(next_shot, 'speakerKey', None)) or ''
    )
    same_speaker = (not prev_sp) or (not next_sp) or (prev_sp == next_sp)
    if not same_speaker:
        return False
    if next_ds is not None and bool(getattr(next_ds, 'isContinuation', False)):
        return True
    if prev_line.endswith(('，', ',', '、', '——', '…', ';', '；')):
        return True
    return False


_is_unbroken_speech_continuation = is_unbroken_speech_continuation


def has_temporal_or_continuity_jump(prev_shot: Shot, next_shot: Shot) -> bool:
    """Return True when `prev_shot -> next_shot` crosses a location change or temporal jump."""
    prev_sc = strip_at_prefix(prev_shot.sceneKey or (prev_shot.environmentRef.assetKey if prev_shot.environmentRef else ''))
    next_sc = strip_at_prefix(next_shot.sceneKey or (next_shot.environmentRef.assetKey if next_shot.environmentRef else ''))
    if prev_sc and next_sc and prev_sc != next_sc:
        return True
    if prev_shot.sceneId and next_shot.sceneId and prev_shot.sceneId != next_shot.sceneId:
        return True

    ov = (next_shot.overlayText or '').strip()
    if ov and not next_shot.overlayContinueFromPrev and _TEMPORAL_JUMP_RE.search(ov):
        return True
    for txt in (next_shot.continuityFromPrev, next_shot.firstFrame):
        if txt and _TEMPORAL_JUMP_RE.search(txt):
            return True
    return False


def cross_clip_cut_defect(prev: Shot, following: Shot) -> str | None:
    if has_temporal_or_continuity_jump(prev, following):
        return None
    if is_reaction_lead_in(prev, following):
        return 'l5_cross_clip_severed_reaction'
    subject = dominant_subject_key(prev)
    if subject and subject == dominant_subject_key(following):
        left, right = framing_scale_rank(prev, landing=True), framing_scale_rank(following)
        if left and right and abs(left - right) < 2 and (
            min(left, right) >= 4 or (prev.dominantSubjectKey and following.dominantSubjectKey)
        ):
            return 'l5_cross_clip_jump_cut'
    return None


def _ordered_clip_entity_keys(
    shots: Sequence[Shot],
    assets_by_key: dict[str, Any],
) -> tuple[list[str], list[str]]:
    """Return `(participating_entity_keys, candidate_anchor_priority_keys)` strictly scoped to `shots`."""
    known_keys = tuple(assets_by_key.keys())
    raw_keys: list[str] = []
    focal_chars: list[str] = []
    scene_keys: list[str] = []
    prop_keys: list[str] = []

    for sh in shots:
        for k in collect_shot_referenced_asset_keys(sh, known_asset_keys=known_keys):
            if k in assets_by_key and k not in raw_keys:
                raw_keys.append(k)
        for key in sorted(visible_shot_assets(sh, assets_by_key)):
            if key not in raw_keys:
                raw_keys.append(key)
        for sr in sh.subjectRefs:
            ck = strip_at_prefix(sr.assetKey, known_keys)
            if ck in assets_by_key and assets_by_key[ck].kind == 'character' and ck not in focal_chars:
                focal_chars.append(ck)
        for cr in sh.counterpartRefs:
            ck = strip_at_prefix(cr, known_keys)
            if ck in assets_by_key and assets_by_key[ck].kind == 'character' and ck not in focal_chars:
                focal_chars.append(ck)

    for k in raw_keys:
        kind = assets_by_key[k].kind
        if kind == 'character' and k not in focal_chars:
            focal_chars.append(k)
        elif kind == 'scene' and k not in scene_keys:
            scene_keys.append(k)
        elif kind == 'prop' and k not in prop_keys:
            prop_keys.append(k)

    prop_keys.sort(key=lambda key: not assets_by_key[key].isPlotCritical)
    anchor_priority: list[str] = [*focal_chars, *scene_keys, *prop_keys]
    participating = [*scene_keys, *focal_chars, *prop_keys]
    return participating, anchor_priority


def format_clip_shot_range_label(shot_numbers: Sequence[str]) -> str:
    if not shot_numbers:
        return '1-1-01'
    if len(shot_numbers) == 1:
        return shot_numbers[0]
    first = shot_numbers[0]
    last = shot_numbers[-1]
    if '-' in first and '-' in last:
        f_prefix, _, _ = first.rpartition('-')
        l_prefix, _, l_tail = last.rpartition('-')
        if f_prefix and f_prefix == l_prefix and l_tail:
            return f'{first}~{l_tail}'
    return f'{first}~{last}'


def compute_intensity_soft_target_ms(
    peak_intensity: int,
    *,
    min_clip_ms: int,
    hard_pack_cap_ms: int,
) -> int:
    """Compute intensity-driven soft target clip duration inside `[min_clip_ms, hard_pack_cap_ms]`:
    - Climax / peak runs (`intensity >= 8`): soft target at `hard_pack_cap_ms` (`~14–15s`).
    - Mid-tension clash runs (`5 <= intensity <= 7`): cohesive `~13–14.5s` (`0.88–0.96 * hard_pack_cap_ms`) so 3–5 beat sub-shots pack cleanly without fragmenting into 7–8s half-clips.
    - Establish / breather / transition runs (`intensity <= 4`): brisk `~7–9s` (`0.48–0.60 * hard_pack_cap_ms`).
    """
    if hard_pack_cap_ms <= min_clip_ms:
        return min_clip_ms
    if peak_intensity >= 8:
        raw = hard_pack_cap_ms
    elif peak_intensity >= 5:
        raw = int(round(hard_pack_cap_ms * (0.88 + 0.04 * (peak_intensity - 5))))
    else:
        raw = int(round(hard_pack_cap_ms * (0.48 + 0.04 * max(0, peak_intensity - 1))))
    return max(min_clip_ms, min(hard_pack_cap_ms, int(round(raw / 500.0) * 500)))


def scoped_clip_shots(shots: tuple[Shot, ...], group_sizes: Counter[str]) -> tuple[Shot, ...]:
    """A whole-group header cannot describe a fragment. Let the compiler rebuild it from shot fields."""
    included = Counter(sh.beatGroupId for sh in shots if sh.beatGroupId)
    return tuple(
        sh.model_copy(update={'clipSceneBlocking': None, 'clipAudioDirection': None})
        if sh.beatGroupId and included[sh.beatGroupId] < group_sizes[sh.beatGroupId]
        and (sh.clipSceneBlocking or sh.clipAudioDirection)
        else sh
        for sh in shots
    )


def plan_capability_clips(
    plan: Storyboard,
    capabilities: VideoCapabilityProfile,
    *,
    available_anchor_keys: AbstractSet[str] | None = None,
    unpacked_shot_keys: AbstractSet[str] = frozenset(),
    max_subshots_per_clip: int = 5,
) -> tuple[ClipPlan, ...]:
    """Deterministically pack Stage 2 fine-grained sub-shots into Stage 3 `ClipPlan` units
    using capability bounds AND intensity-driven dynamic duration variation (zero model-name branches).
    """
    assets_by_key = {a.key: a for a in plan.assets}
    segments_by_id: dict[str, L3Segment] = {seg.id: seg for seg in plan.l3Segments}
    anchor_pool = set(available_anchor_keys) if available_anchor_keys is not None else set(assets_by_key.keys())
    unpacked_norm = {k.strip() for k in unpacked_shot_keys if k and k.strip()}
    number_counts = Counter(sh.number for scene in plan.scenes for sh in scene.shots)

    effective_max_subshots = (
        1 if capabilities.maxDurationMs <= SINGLE_SHOT_MAX_MS else max(1, min(5, max_subshots_per_clip))
    )
    hard_pack_cap_ms = min(capabilities.maxDurationMs, capabilities.targetPackWindowMs)
    max_refs = capabilities.maxReferenceImages
    has_explicit_intensities = any(
        sh.tensionIntensity is not None for sc in plan.scenes for sh in sc.shots
    )

    clips: list[ClipPlan] = []
    global_shot_idx = 0
    clip_counter = 0

    def _shot_intensity(sh: Shot) -> int:
        seg = segments_by_id.get(sh.segmentId) if sh.segmentId else None
        return infer_shot_tension_intensity(sh, seg)

    def _snap_compile_ms(dur_ms: int) -> tuple[int, Literal['duration_exceeds_max', 'no_supported_duration_tier'] | None]:
        if not capabilities.durationBoundsFeasible:
            if capabilities.supportedDurationsSec:
                nearest_sec = min(capabilities.supportedDurationsSec, key=lambda s: abs(round(s * 1000) - dur_ms))
                fallback = max(1000, int(round(nearest_sec * 1000)))
            else:
                fallback = max(capabilities.minDurationMs, min(capabilities.maxDurationMs, dur_ms))
            if dur_ms > capabilities.maxDurationMs:
                return fallback, 'duration_exceeds_max'
            return fallback, 'no_supported_duration_tier'
        try:
            snapped = compute_compile_clip_duration_ms(
                dur_ms,
                min_clip_ms=capabilities.minDurationMs,
                max_clip_ms=capabilities.maxDurationMs,
                supported_durations_sec=capabilities.supportedDurationsSec,
            )
        except ValueError:
            if capabilities.supportedDurationsSec:
                nearest_sec = min(capabilities.supportedDurationsSec, key=lambda s: abs(round(s * 1000) - dur_ms))
                fallback = max(1000, int(round(nearest_sec * 1000)))
            else:
                fallback = max(capabilities.minDurationMs, min(capabilities.maxDurationMs, dur_ms))
            return fallback, 'no_supported_duration_tier'
        if dur_ms > capabilities.maxDurationMs or dur_ms > snapped:
            return snapped, 'duration_exceeds_max'
        return snapped, None

    def _finalize_clip(
        scene_idx: int,
        scene_id: str,
        scene_title: str,
        group: list[tuple[str, Shot]],
    ) -> ClipPlan:
        nonlocal clip_counter
        clip_counter += 1
        sub_keys = tuple(item[0] for item in group)
        sub_shots = scoped_clip_shots(tuple(item[1] for item in group), group_sizes)
        sub_nums = tuple(sh.number for sh in sub_shots)
        total_dur_ms = sum(sh.durationMs for sh in sub_shots)
        compile_ms, infeasible_reason = _snap_compile_ms(total_dur_ms)
        exceeds_max = total_dur_ms > capabilities.maxDurationMs or infeasible_reason == 'duration_exceeds_max'
        peak_int = max(_shot_intensity(sh) for sh in sub_shots)
        soft_ms = compute_intensity_soft_target_ms(
            peak_int,
            min_clip_ms=capabilities.minDurationMs,
            hard_pack_cap_ms=hard_pack_cap_ms,
        )
        participating, anchor_priority = _ordered_clip_entity_keys(sub_shots, assets_by_key)
        anchor_candidates = [k for k in anchor_priority if k in anchor_pool]
        if max_refs is not None:
            attached = tuple(anchor_candidates[:max_refs])
            dropped = tuple(anchor_candidates[max_refs:])
        else:
            attached = tuple(anchor_candidates)
            dropped = ()
        attached_set = set(attached)
        unattached = tuple(k for k in participating if k not in attached_set)

        participating_chars = [k for k in participating if assets_by_key[k].kind == 'character']
        in_frame_open, off_frame_open = resolve_shot_frame_presence(
            sub_shots[0],
            participating_chars,
            assets_by_key,
        )
        return ClipPlan(
            clipIndex=clip_counter,
            clipKey=sub_keys[0],
            clipLabel=format_clip_shot_range_label(sub_nums),
            sceneIndex=scene_idx,
            sceneId=scene_id,
            sceneTitle=scene_title,
            shots=sub_shots,
            subShotKeys=sub_keys,
            subShotNumbers=sub_nums,
            durationMs=total_dur_ms,
            compileClipDurationMs=compile_ms,
            participatingEntityKeys=tuple(participating),
            attachedReferenceKeys=attached,
            droppedReferenceKeys=dropped,
            unattachedEntityKeys=unattached,
            inFrameCharacterKeys=in_frame_open,
            offFrameCharacterKeys=off_frame_open,
            peakTensionIntensity=peak_int,
            softTargetDurationMs=soft_ms,
            isPackedMultiShot=(len(sub_shots) > 1),
            feasible=(infeasible_reason is None),
            exceedsMaxDuration=exceeds_max,
            infeasibleReason=infeasible_reason,
        )

    def _fits(shots: list[Shot]) -> bool:
        if len(shots) > effective_max_subshots or sum(sh.durationMs for sh in shots) > hard_pack_cap_ms:
            return False
        if not max_refs:
            return True
        _, priority = _ordered_clip_entity_keys(shots, assets_by_key)
        return sum(key in anchor_pool for key in priority) <= max_refs

    for scene_idx, scene in enumerate(plan.scenes, 1):
        sc_id = scene.sceneId or f'{plan.episodeId}-{scene_idx}'
        group_sizes = Counter(sh.beatGroupId for sh in scene.shots if sh.beatGroupId)
        current_group: list[tuple[str, Shot]] = []

        for index, shot in enumerate(scene.shots):
            following = scene.shots[index + 1] if index + 1 < len(scene.shots) else None
            global_shot_idx += 1
            s_key = effective_shot_key(shot, global_shot_idx)
            is_unpacked = (s_key in unpacked_norm) or (number_counts[shot.number] == 1 and shot.number in unpacked_norm)

            if not current_group:
                current_group.append((s_key, shot))
                if is_unpacked or effective_max_subshots <= 1:
                    clips.append(_finalize_clip(scene_idx, sc_id, scene.title, current_group))
                    current_group = []
                continue

            if is_unpacked:
                clips.append(_finalize_clip(scene_idx, sc_id, scene.title, current_group))
                clips.append(_finalize_clip(scene_idx, sc_id, scene.title, [(s_key, shot)]))
                current_group = []
                continue

            prev_shot = current_group[-1][1]
            cur_dur_ms = sum(item[1].durationMs for item in current_group)
            candidate_dur_ms = cur_dur_ms + shot.durationMs
            merged_shots = [*(item[1] for item in current_group), shot]

            is_speech_cont = _is_unbroken_speech_continuation(prev_shot, shot)
            prev_bg = (getattr(prev_shot, 'beatGroupId', None) or '').strip()
            next_bg = (getattr(shot, 'beatGroupId', None) or '').strip()
            same_beat_group = bool(prev_bg and next_bg and prev_bg == next_bg)
            next_is_skill_direct_open = bool((getattr(shot, 'clipSceneBlocking', None) or '').strip())
            min_multi_unit_ms = (
                min(9000, int(round(hard_pack_cap_ms * 0.6)))
                if (effective_max_subshots >= 2 and hard_pack_cap_ms >= 10000)
                else capabilities.minDurationMs
            )
            beat_group_boundary = bool(
                prev_bg
                and next_bg
                and prev_bg != next_bg
                and not is_speech_cont
                and (
                    (next_is_skill_direct_open and cur_dur_ms >= capabilities.minDurationMs)
                    or (len(current_group) >= 2 and cur_dur_ms >= min_multi_unit_ms)
                    or cur_dur_ms >= min(11000, int(round(hard_pack_cap_ms * 0.75)))
                )
            )

            continuity_jump = has_temporal_or_continuity_jump(prev_shot, shot)
            hard_split = continuity_jump or not _fits(merged_shots)

            cur_peak_int = max(_shot_intensity(item[1]) for item in current_group)
            next_int = _shot_intensity(shot)
            merged_peak_int = max(cur_peak_int, next_int)
            soft_target_ms = (
                compute_intensity_soft_target_ms(
                    merged_peak_int,
                    min_clip_ms=capabilities.minDurationMs,
                    hard_pack_cap_ms=hard_pack_cap_ms,
                )
                if (has_explicit_intensities or plan.l3Segments)
                else hard_pack_cap_ms
            )
            sharp_intensity_shift = (
                not is_speech_cont
                and not same_beat_group
                and (has_explicit_intensities or bool(plan.l3Segments))
                and cur_dur_ms >= capabilities.minDurationMs
                and (
                    (cur_peak_int >= 8 and next_int <= 4)
                    or (cur_peak_int <= 4 and next_int >= 7 and len(current_group) >= 2)
                )
            )
            soft_overflow = (
                not is_speech_cont
                and not same_beat_group
                and len(current_group) >= 2
                and cur_dur_ms >= capabilities.minDurationMs
                and candidate_dur_ms > soft_target_ms
            )

            prev_two_equal_dur = (
                len(clips) >= 2
                and round(clips[-1].durationMs / 1000.0) == round(clips[-2].durationMs / 1000.0)
            )
            repeated_sec = round(clips[-1].durationMs / 1000.0) if prev_two_equal_dur else -1
            if prev_two_equal_dur and not hard_split and not is_speech_cont and not same_beat_group:
                cur_sec = round(cur_dur_ms / 1000.0)
                cand_sec = round(candidate_dur_ms / 1000.0)
                if soft_overflow and cur_sec == repeated_sec and cand_sec != repeated_sec:
                    soft_overflow = False
                elif (
                    not soft_overflow
                    and len(current_group) >= 2
                    and cur_dur_ms >= capabilities.minDurationMs
                    and cand_sec == repeated_sec
                    and cur_sec != repeated_sec
                ):
                    soft_overflow = True

            split = hard_split or beat_group_boundary or sharp_intensity_shift or soft_overflow
            if (following and is_reaction_lead_in(shot, following)
                    and not has_temporal_or_continuity_jump(shot, following)
                    and _fits([shot, following]) and not _fits([*merged_shots, following])):
                clips.append(_finalize_clip(scene_idx, sc_id, scene.title, current_group))
                current_group = [(s_key, shot)]
                continue
            if not continuity_jump and (split or prev_bg != next_bg):
                defect = cross_clip_cut_defect(prev_shot, shot)
                if defect or (hard_split and is_speech_cont):
                    start = len(current_group) - 1
                    while start > 0:
                        left, right = current_group[start - 1][1], current_group[start][1]
                        if not (is_unbroken_speech_continuation(left, right) or cross_clip_cut_defect(left, right)):
                            break
                        start -= 1
                    carried = [*current_group[start:], (s_key, shot)]
                    if start > 0 and _fits([item[1] for item in carried]):
                        clips.append(_finalize_clip(scene_idx, sc_id, scene.title, current_group[:start]))
                        current_group = carried
                        continue
                    if not hard_split:
                        split = False

            if hard_split and is_speech_cont and not continuity_jump:
                sent_start = len(current_group) - 1
                while sent_start > 0:
                    prev_sh_i = current_group[sent_start - 1][1]
                    prev_l_i = (
                        (prev_sh_i.dialogueSpec.line if prev_sh_i.dialogueSpec and prev_sh_i.dialogueSpec.line else prev_sh_i.dialogue)
                        or ''
                    ).strip()
                    if prev_l_i.endswith(('。', '！', '？', '!', '?', '.')):
                        break
                    if not _is_unbroken_speech_continuation(prev_sh_i, current_group[sent_start][1]):
                        break
                    sent_start -= 1
                carried_sent = [*current_group[sent_start:], (s_key, shot)]
                if (sent_start > 0 and _fits([item[1] for item in carried_sent])
                        and not cross_clip_cut_defect(current_group[sent_start - 1][1], carried_sent[0][1])):
                    clips.append(_finalize_clip(scene_idx, sc_id, scene.title, current_group[:sent_start]))
                    current_group = carried_sent
                    continue

            if split:
                clips.append(_finalize_clip(scene_idx, sc_id, scene.title, current_group))
                current_group = [(s_key, shot)]
            else:
                current_group.append((s_key, shot))

        if current_group:
            clips.append(_finalize_clip(scene_idx, sc_id, scene.title, current_group))

    return tuple(clips)
