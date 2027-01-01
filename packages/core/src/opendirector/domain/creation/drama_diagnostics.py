"""Stage 2b · L5 Three-Chain Non-Mutating Diagnostics, POV Consistency, Trim Proposals & Layer 1 Artifact Readback."""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from itertools import groupby
import math
import re
from typing import Any, Literal

from pydantic import Field

from .base import Contract
from .drama_clip_planner import (
    ClipPlan,
    VideoCapabilityProfile,
    cross_clip_cut_defect,
    has_temporal_or_continuity_jump,
    framing_scale_rank,
    is_unbroken_speech_continuation,
    plan_capability_clips,
)
from .drama_continuity import prop_continuity
from .drama_prompt_compiler import compile_clip_prompts, lint_clean_room_prompt_leaks
from .drama_registry import (
    L1Constitution,
    MissingAnchorItem,
    build_l1_constitution,
    compute_storyboard_blast_radius,
    format_mm_ss,
    parse_entity_token,
    reconcile_clip_anchors,
    resolve_state_effective_shot_map,
    scan_at_entity_keys,
    shot_order_tuple,
    should_admit_prop_to_registry,
    strip_at_prefix,
)
from .drama_script import (
    static_opening_frame,
    L3_FORBIDDEN_CAMERA_TERMS,
    extract_dialogue_turns,
    L3Segment,
    count_spoken_units,
    extract_pure_spoken_text,
    infer_camera_movement_kind,
    SINGLE_SHOT_MAX_MS,
    Shot,
    effective_shot_key,
    is_reaction_lead_in,
    is_silent_reaction,
    storyboard_clip_bounds_ms,
)
from .project import ProjectSnapshot

L5ChainId = Literal['chain1_narrative', 'chain2_asset', 'chain3_timing']
L5AuditPassId = Literal['pass1_information', 'pass2_rhythm', 'pass3_immersion']
L5Severity = Literal['blocker', 'warning']
ReadbackStage = Literal['draft', 'place']


class L5GateIssue(Contract):
    """Non-mutating L5 3-pass / 3-chain verification finding with explicit user-selectable suggestion."""

    id: str = Field(min_length=1, max_length=160, description='Deterministic issue identifier.')
    chain: L5ChainId = Field(description='L5 verification chain identifier.')
    auditPass: L5AuditPassId | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Single-focus audit pass: pass1_information (信息审), pass2_rhythm (节奏审), pass3_immersion (代入审).',
    )
    severity: L5Severity = Field(description='Blocker or warning severity.')
    code: str = Field(min_length=1, max_length=80, description='Machine-readable L5 rule code.')
    shotId: str | None = Field(
        default=None, exclude_if=lambda value: value is None, description='Related shot number, if any.'
    )
    segmentId: str | None = Field(
        default=None, exclude_if=lambda value: value is None, description='Related L3 segment ID, if any.'
    )
    assetKey: str | None = Field(
        default=None, exclude_if=lambda value: value is None, description='Related L2 asset key or name, if any.'
    )
    message: str = Field(min_length=1, max_length=1000, description='Localized human-readable issue summary.')
    suggestion: str | None = Field(
        default=None,
        max_length=1000,
        exclude_if=lambda value: value is None,
        description='Candidate user-approved action suggestion.',
    )
    actionKind: str | None = Field(
        default=None,
        max_length=64,
        exclude_if=lambda value: value is None,
        description='Optional UI quick-fix action kind.',
    )
    actionParams: dict[str, Any] = Field(
        default_factory=dict,
        exclude_if=lambda value: not value,
        description='Optional structured parameters for the user-clicked quick fix.',
    )


class ReadbackDiscrepancy(Contract):
    """Single mismatch discovered when reading back a persisted artifact from storage."""

    code: str = Field(min_length=1, max_length=80, description='Machine-readable discrepancy code.')
    severity: Literal['error', 'warning'] = Field(default='error', description='Error or warning severity.')
    targetId: str | None = Field(
        default=None, exclude_if=lambda value: value is None, description='Related shot, node, clip, or asset ID.'
    )
    expected: str | None = Field(
        default=None, exclude_if=lambda value: value is None, description='Expected value before persistence.'
    )
    actual: str | None = Field(
        default=None, exclude_if=lambda value: value is None, description='Actual value read back from storage.'
    )
    message: str = Field(min_length=1, max_length=1000, description='Localized human-readable discrepancy report.')


class ArtifactReadbackReport(Contract):
    """Layer 1 honest readback verification report after writing a draft or placing it on the canvas."""

    stage: ReadbackStage = Field(description='Persistence boundary verified by readback.')
    passed: bool = Field(default=True, description='True only when every persisted item, order, duration, and reference matches.')
    checkedCounts: dict[str, int] = Field(
        default_factory=dict, description='Counts of persisted entities inspected during readback.'
    )
    discrepancies: tuple[ReadbackDiscrepancy, ...] = Field(
        default=(), description='All readback mismatches honestly reported without masking.'
    )
    summary: str = Field(default='', max_length=1000, description='Localized summary of Layer 1 readback verification.')


class StoryboardTrimProposal(Contract):
    """User-confirmable trim/merge/delete proposal generated when episode exceeds target duration by >20%."""

    id: str = Field(min_length=1, max_length=120, description='Deterministic proposal ID.')
    action: Literal['merge', 'tighten', 'delete'] = Field(description='Suggested user-confirmable trim action.')
    shotNumbers: tuple[str, ...] = Field(min_length=1, description='Shot numbers affected by this proposal.')
    segmentId: str | None = Field(
        default=None, exclude_if=lambda value: value is None, description='Parent L3 segment ID, if any.'
    )
    savedSec: float = Field(gt=0.0, description='Estimated seconds saved if user applies this proposal.')
    targetDurationMs: int | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Resulting durationMs for tightened or merged shot when applicable.',
    )
    reason: str = Field(min_length=1, max_length=600, description='Localized rationale based on narrative density.')
    narrativeImpact: str = Field(
        min_length=1, max_length=600, description='Localized explanation of plot/dialogue impact.'
    )


class L5GateChecklist(Contract):
    """Structured L5 3-chain verification gate summary (never silently mutates storyboard)."""

    passed: bool = Field(default=True, description='True when blockerCount == 0.')
    qualityPassed: bool = Field(
        default=True,
        description='True when all 3 quality chains have zero blockers, zero missing fields/lines, and are within +20% target duration.',
    )
    blockerCount: int = Field(default=0, ge=0, description='Total blocking L5 issues.')
    warningCount: int = Field(default=0, ge=0, description='Total warning L5 issues.')
    fastCutTrimShotCount: int = Field(
        default=0, ge=0, description='Number of shots shorter than the minimum model clip duration.'
    )
    twoSecondFastCutCount: int = Field(
        default=0, ge=0, description='Count of <= 2.0s fast-cut shots.'
    )
    speechOverflowShotIds: tuple[str, ...] = Field(
        default=(), description='Shot numbers whose pure spoken dialogue exceeds 4.0 chars/sec.'
    )
    unregisteredCharacterNames: tuple[str, ...] = Field(
        default=(), description='Recurring human role names appearing in L4 without an L2 character card.'
    )
    targetDurationSec: int = Field(
        default=90, ge=0, description='Requested episode target runtime in seconds (0 = natural unlimited duration).'
    )
    actualDurationSec: float = Field(
        default=0.0, ge=0.0, description='Actual summed L4 shot duration in seconds.'
    )
    spokenDialogueFloorSec: float = Field(
        default=0.0,
        ge=0.0,
        description='Minimum natural speaking time in seconds required to read all verbatim dialogue at 3.5 CJK chars/s.',
    )
    totalTightenableSec: float = Field(
        default=0.0,
        ge=0.0,
        description='Total non-dialogue hold slack in seconds removable via 1-click Tighten Slack without cutting lines.',
    )
    episodeOverBudget: bool = Field(
        default=False, description='True when actualDurationSec > targetDurationSec * 1.20.'
    )
    overBudgetPct: float = Field(
        default=0.0, ge=0.0, description='Percentage by which actualDurationSec exceeds targetDurationSec.'
    )
    excessSec: float = Field(
        default=0.0, ge=0.0, description='Seconds above targetDurationSec when over budget.'
    )
    missingDialogueCount: int = Field(
        default=0, ge=0, description='Number of source spoken lines missing or altered across L4 shots.'
    )
    trimProposals: tuple[StoryboardTrimProposal, ...] = Field(
        default=(), description='Ranked user-confirmable trim/merge/delete proposals when episodeOverBudget is True.'
    )
    missingAnchors: tuple[MissingAnchorItem, ...] = Field(
        default=(),
        exclude_if=lambda value: not value,
        description='Pass 1 missing-anchor reconciliation checklist across packed clips.',
    )
    auditPassCounts: dict[str, int] = Field(
        default_factory=dict,
        exclude_if=lambda value: not value,
        description='Issue counts per single-focus audit pass (pass1_information, pass2_rhythm, pass3_immersion).',
    )
    items: tuple[L5GateIssue, ...] = Field(default=(), description='Ordered L5 findings.')


def _extract_shot_size_prefix(shot: Any) -> str:
    explicit = (getattr(shot, 'shotSize', None) or '').strip()
    if explicit:
        return explicit
    combined = (getattr(shot, 'shotSizeAndAngle', None) or '').strip()
    if combined:
        return re.split(r'[·・/|｜\-\s]+', combined, maxsplit=1)[0].strip()
    vis = (getattr(shot, 'visualPrompt', None) or getattr(shot, 'text', '') or '').strip()
    for candidate in (
        '大特写', '特写', '双人中近景', '中近景', '近景', '双人中景',
        '侧面中景', '中景', '中全景', '全身景', '全景', '大远景', '远景',
    ):
        if candidate in vis[:18]:
            return candidate
    return ''


def _motion_rank(shot: Any) -> int:
    mk = infer_camera_movement_kind(shot)
    return 2 if mk == 'compound' else (1 if mk == 'single' else 0)


def _is_bare_vague_camera_move(move: str | None) -> bool:
    if not move:
        return False
    m = move.strip().rstrip('。.')
    if m in {'固定', '锁机位', '固定机位', '静止', 'Static', 'Fixed', 'Locked', 'Lock-off'}:
        return False
    if m in {'推镜头', '拉镜头', '摇镜头', '移镜头', '跟镜头', '推镜', '拉镜', '摇镜', '运镜', '跟拍', 'Zoom', 'Pan', 'Push in'}:
        return True
    return False


_LOW_UPWARD_CAMERA_RE = re.compile(
    r'(?:仰拍|微仰|略仰|低机位仰视|从坐姿视高仰视|坐姿仰视|蹲姿仰视|low[-\s]?angle|looking\s+up\s+at)',
    re.IGNORECASE,
)
_HIGH_DOWNWARD_CAMERA_RE = re.compile(
    r'(?:俯拍|高机位俯视|居高临下俯视|居高临下俯看|顶拍俯视|high[-\s]?angle|bird\'?s[-\s]?eye|looking\s+down\s+at)',
    re.IGNORECASE,
)
_FIRST_PERSON_POV_RE = re.compile(
    r'(?:(?:^|[·・\s，,：:])(?P<who_zh>@[A-Za-z0-9_]+|[A-Za-z\u4e00-\u9fff]{2,12}?)(?:的)?(?:第一人称)?主观(?:视角|镜头)|'
    r'(?:first[-\s]?person\s+)?pov\s+of\s+(?P<who_en>@[A-Za-z0-9_]+|[A-Za-z][A-Za-z\s]{1,20}))',
    re.IGNORECASE,
)
_MIRROR_REFLECTION_RE = re.compile(r'(?:镜子|镜中|倒影|反光|玻璃映出|mirror|reflection)', re.IGNORECASE)


def check_shot_pov_angle_consistency(
    scenes: Sequence[Any],
    assets_by_key: dict[str, Any],
    *,
    locale: str = 'zh-CN',
) -> list[L5GateIssue]:
    """Detect general camera elevation & POV contradictions within a shot or across adjacent eyeline cuts."""
    is_en = locale == 'en-US'
    issues: list[L5GateIssue] = []

    for sc in scenes:
        sc_shots = list(getattr(sc, 'shots', ()) or ())
        for idx, sh in enumerate(sc_shots):
            framing = (getattr(sh, 'shotSizeAndAngle', None) or getattr(sh, 'cameraAngle', None) or '').strip()
            cont = (getattr(sh, 'continuityFromPrev', None) or '').strip()
            ff = (getattr(sh, 'firstFrame', None) or getattr(sh, 'visualPrompt', None) or '').strip()

            framing_is_low = bool(_LOW_UPWARD_CAMERA_RE.search(framing))
            framing_is_high = bool(_HIGH_DOWNWARD_CAMERA_RE.search(framing))
            cont_is_low = bool(_LOW_UPWARD_CAMERA_RE.search(cont))
            cont_is_high = bool(_HIGH_DOWNWARD_CAMERA_RE.search(cont))
            ff_cam_high = bool(re.search(r'(?:镜头|机位|画面)(?:从上方)?(?:居高临下)?俯拍|high[-\s]?angle\s+camera\s+looking\s+down', ff, re.IGNORECASE))
            ff_cam_low = bool(re.search(r'(?:镜头|机位|画面)(?:贴地|低位)?仰拍|low[-\s]?angle\s+camera\s+looking\s+up', ff, re.IGNORECASE))

            contradiction_found = (
                (framing_is_low and (framing_is_high or cont_is_high or ff_cam_high))
                or (framing_is_high and (cont_is_low or ff_cam_low))
            )

            if not contradiction_found and idx > 0:
                prev_sh = sc_shots[idx - 1]
                prev_ff = f"{getattr(prev_sh, 'firstFrame', '') or ''} {getattr(prev_sh, 'actionAndLanding', '') or ''}"
                if (
                    re.search(r'(?:坐姿视高|坐在椅上仰视|跪坐在地仰视|seated\s+eye[-\s]?level\s+looking\s+up)', cont, re.IGNORECASE)
                    and framing_is_high
                ) or (
                    re.search(r'(?:站立俯视坐着|standing\s+looking\s+down\s+at\s+seated)', cont, re.IGNORECASE)
                    and framing_is_low
                ):
                    _ = prev_ff
                    contradiction_found = True

            if contradiction_found:
                issues.append(
                    L5GateIssue(
                        id=f'c1-povangle-{sh.number}',
                        chain='chain1_narrative',
                        auditPass='pass3_immersion',
                        severity='warning',
                        code='l4_pov_angle_contradiction',
                        shotId=sh.number,
                        segmentId=getattr(sh, 'segmentId', None),
                        message=(
                            f"Shot {sh.number} contains contradictory camera elevation / reverse-eyeline cues ('{framing}' vs continuity/composition)."
                            if is_en
                            else f"镜头 {sh.number} 的机位俯仰角与视线衔接矛盾（「{framing}」与上下镜视线/构图方向冲突）。"
                        ),
                        suggestion=(
                            'Align camera elevation with the viewer eyeline (e.g. seated viewer looking up at standing subject -> low-angle upward shot).'
                            if is_en
                            else '请统一机位高度与视线方向（如坐姿角色望向站立者应配微仰机位，站立者望向坐姿者配微俯机位）。'
                        ),
                    )
                )
                continue

            m_pov = _FIRST_PERSON_POV_RE.search(f'{framing} {cont}')
            if m_pov and ff and not _MIRROR_REFLECTION_RE.search(ff):
                raw_who = (m_pov.group('who_zh') or m_pov.group('who_en') or '').strip()
                who_key = strip_at_prefix(raw_who)
                who_asset = assets_by_key.get(who_key)
                who_names = [n for n in (raw_who, f'@{who_key}' if who_key else '', getattr(who_asset, 'name', '') if who_asset else '') if n]
                if any(
                    re.search(
                        rf'(?:[坐跪站立躺]在[^，。；\n]{{0,8}}的)?{re.escape(nm)}(?:正面|全身|坐在|跪在|站在|抬头|低头|的脸|的双眼|\'s\s+face\s+fills\s+the\s+frame|stands\s+center\s+frame)',
                        ff,
                        re.IGNORECASE,
                    )
                    for nm in who_names
                ):
                    issues.append(
                        L5GateIssue(
                            id=f'c1-povself-{sh.number}',
                            chain='chain1_narrative',
                            auditPass='pass3_immersion',
                            severity='warning',
                            code='l4_pov_angle_contradiction',
                            shotId=sh.number,
                            segmentId=getattr(sh, 'segmentId', None),
                            message=(
                                f"Shot {sh.number} declares a first-person POV of '{who_names[-1]}' while placing '{who_names[-1]}' center-frame without a mirror/reflection."
                                if is_en
                                else f"镜头 {sh.number} 标注为「{who_names[-1]}」第一人称主观视角，但画面中却直接拍到了其本人正面/全身（且无镜面反光）。"
                            ),
                            suggestion=(
                                'Either show only what the POV character sees (or their hands in foreground), or switch framing label to over-the-shoulder / objective angle.'
                                if is_en
                                else '建议改为仅呈现其视线所见目标（或前景仅露双手），或将景别改为过肩/客观机位。'
                            ),
                        )
                    )
    return issues


def uncovered_beats(expected: Sequence, cited: Sequence) -> list:
    """Check first occurrences, allowing one shot to cover concurrent beats and continuations to repeat citations."""
    positions = {}
    for index, source in enumerate(cited):
        positions.setdefault(source, index)
    last = -1
    missing = []
    for source in expected:
        position = positions.get(source, -1)
        if position <= last:
            missing.append(source)
        else:
            last = position
    return missing


def dialogue_defects(
    expected: Sequence[tuple[str | None, str]],
    actual: Sequence[tuple[str, str, bool]],
    names: Sequence[str],
) -> list[tuple[str, str, str]]:
    """Consume each complete speaker turn once. Only explicit continuations extend the preceding turn."""
    def canonical(name: str | None) -> str:
        key = (name or '').strip().casefold()
        if not key or key in full_names:
            return key
        matches = [n for n in full_names if re.split(r'[·・]', n)[0] == key]
        return matches[0] if len(matches) == 1 else key

    def speech(line: str) -> str:
        return re.sub(r'\s+', '', line.strip(' “”"「」『』'))

    full_names = {name.strip().casefold() for name in names}
    turns: list[tuple[str, str]] = []
    for name, line, continuation in actual:
        speaker = canonical(name)
        if continuation and turns and turns[-1][0] == speaker:
            turns[-1] = (speaker, turns[-1][1] + speech(line))
        elif line.strip():
            turns.append((speaker, speech(line)))

    defects = []
    cursor = 0
    consumed = set()
    for name, line in expected:
        speaker = canonical(name)
        text = speech(line)
        matches = [i for i, (sp, utterance) in enumerate(turns)
                   if i not in consumed and (not speaker or sp == speaker) and utterance == text]
        hit = next((i for i in matches if i >= cursor), None)
        if hit is not None:
            consumed.add(hit)
            cursor = hit + 1
        elif matches:
            consumed.add(matches[0])
            defects.append(('l4_dialogue_order_inverted', name or '', line))
        else:
            defects.append(('l4_missing_or_altered_dialogue', name or '', line))
    for index, (speaker, text) in enumerate(turns):
        if index not in consumed:
            if any(turns[i] == (speaker, text) for i in consumed):
                defects.append(('l5_duplicate_staged_dialogue', speaker, text))
            elif not defects:
                defects.append(('l4_unexpected_dialogue', speaker, text))
    return defects


def storyboard_dialogue_defects(expected_lines, shots, assets_by_key):
    return dialogue_defects(
        [(item.speaker, item.line) for item in expected_lines],
        [(turn.speakerName, turn.text, turn.isContinuation)
         for shot in shots for turn in extract_dialogue_turns(shot, assets_by_key)],
        [asset.name for asset in assets_by_key.values() if asset.kind == 'character'],
    )


def _prose_asset_tokens(shot: Any, known_keys: Sequence[str]) -> list[str]:
    tokens = []
    for text in (shot.firstFrame or shot.visualPrompt, shot.actionAndLanding or shot.motionPrompt):
        tokens.extend(scan_at_entity_keys(text, known_keys))
    for text in (shot.shotProse, shot.clipSceneBlocking, shot.clipAudioDirection, shot.blockingPosition, shot.facingDirection):
        tokens.extend(
            token for token in scan_at_entity_keys(text, known_keys)
            if token.lstrip('@').startswith(('char_', 'scene_', 'prop_', 'unregistered:'))
        )
    return tokens


def _shot_targets(plan: Any):
    inferred = {}
    for seg in plan.l3Segments:
        for number in seg.shotIds:
            label = (seg.sceneId, number)
            inferred[label] = seg.id if label not in inferred else None
    scenes, targets = [], {}
    index = 0
    for i, scene in enumerate(plan.scenes, 1):
        scene_id = scene.sceneId or f'{plan.episodeId}-{i}'
        shots = []
        for shot in scene.shots:
            if not shot.segmentId and (owner := inferred.get((scene_id, shot.number))):
                shot = shot.model_copy(update={'segmentId': owner})
            shots.append(shot)
            index += 1
            key = effective_shot_key(shot, index)
            for segment in {None, shot.segmentId}:
                target = (segment, shot.number)
                targets[target] = key if target not in targets else None
        scenes.append(scene.model_copy(update={'shots': tuple(shots)}))
    return scenes, targets


def run_l5_gate_checklist(
    plan: Any,
    *,
    snapshot: ProjectSnapshot | None = None,
    require_ready_anchors: bool = False,
    capabilities: VideoCapabilityProfile | None = None,
    planned_clips: tuple[ClipPlan, ...] | None = None,
    locale: str = 'zh-CN',
) -> L5GateChecklist:
    """Execute Chain 1 (Narrative->Shot & POV), Chain 2 (Asset Integrity), and Chain 3 (Timing & Pacing).
    STRICT NON-MUTATION RULE: never modifies durations, shots, or assets in place.
    """
    is_en = locale == 'en-US'
    issues: list[L5GateIssue] = []
    l1: L1Constitution = getattr(plan, 'l1Constitution', None) or build_l1_constitution(
        aspect_ratio=plan.style.aspectRatio if getattr(plan, 'style', None) else '9:16',
        locale=locale,
    )
    if capabilities is None:
        min_ms, max_ms = storyboard_clip_bounds_ms(plan)
        max_refs = getattr(plan.style, 'maxReferenceImages', None)
        capabilities = VideoCapabilityProfile(
            minDurationMs=min_ms,
            maxDurationMs=max_ms,
            targetPackWindowMs=min(max_ms, 15000),
            maxReferenceImages=l1.maxReferenceImages if max_refs is None else max_refs,
        )
    min_clip_ms = capabilities.minDurationMs
    max_clip_ms = capabilities.maxDurationMs

    assets_by_key = {a.key: a for a in (getattr(plan, 'assets', ()) or ())}
    known_keys = tuple(assets_by_key.keys())
    assets_by_norm_name = {a.name.strip().lower(): a for a in assets_by_key.values()}
    all_shots: list[tuple[int, str, Any]] = []
    scenes, targets = _shot_targets(plan)
    pin_segments: dict[tuple[str, str], str | None] = {}
    shots_by_segment: dict[str, list[Any]] = {}

    for sc_idx, sc in enumerate(scenes, 1):
        sc_id = getattr(sc, 'sceneId', None) or f"{getattr(plan, 'episodeId', '1')}-{sc_idx}"
        for sh in sc.shots:
            all_shots.append((sc_idx, sc_id, sh))
            seg_id = sh.segmentId
            pin = (sh.shotKey or sh.number, sh.number)
            pin_segments[pin] = seg_id if pin not in pin_segments else None
            if seg_id:
                shots_by_segment.setdefault(seg_id, []).append(sh)

    l3_segments: tuple[L3Segment, ...] = tuple(getattr(plan, 'l3Segments', ()) or ())
    for seg in l3_segments:
        ev_lower = seg.event.lower()
        leaked_terms = [term for term in L3_FORBIDDEN_CAMERA_TERMS if term.lower() in ev_lower]
        if leaked_terms:
            issues.append(
                L5GateIssue(
                    id=f'c1-camleak-{seg.id}',
                    chain='chain1_narrative',
                    severity='warning',
                    code='l3_camera_word_leak',
                    segmentId=seg.id,
                    message=(
                        f"L3 segment {seg.id} leaks camera/editing term(s): {', '.join(leaked_terms)}."
                        if is_en
                        else f"L3 片段 {seg.id} 的剧情事件混入了镜头/剪辑词：{'、'.join(leaked_terms)}。"
                    ),
                    suggestion=(
                        'Rewrite L3 event as a pure subject-verb-object plot action and keep framing in L4.'
                        if is_en
                        else '建议将 L3 事件改写为纯主谓宾剧情动作，景别与运镜仅写在 L4。'
                    ),
                )
            )

        seg_shots = shots_by_segment.get(seg.id, [])
        if not seg_shots:
            issues.append(
                L5GateIssue(
                    id=f'c1-emptyseg-{seg.id}',
                    chain='chain1_narrative',
                    severity='blocker',
                    code='l3_event_uncovered',
                    segmentId=seg.id,
                    message=(
                        f"L3 segment {seg.id} ('{seg.event[:40]}') has 0 L4 shots covering it."
                        if is_en
                        else f"L3 片段 {seg.id}（「{seg.event[:40]}」）没有任何 L4 分镜覆盖。"
                    ),
                    suggestion=(
                        'Click Re-break Segment to generate L4 shots for this L3 segment.'
                        if is_en
                        else '请点击该段「重拆本段」补齐对应 L4 镜头。'
                    ),
                    actionKind='rebreak_segment',
                    actionParams={'segmentId': seg.id},
                )
            )
            continue

        if seg.function in {'钩子', '反转', '收尾钩', 'hook', 'reversal', 'cliffhanger'} and len(seg_shots) >= 2:
            tail = seg_shots[-1]
            tail_action = (getattr(tail, 'actionAndLanding', None) or getattr(tail, 'motionPrompt', None) or '').strip()
            tail_dlg = extract_pure_spoken_text(getattr(tail, 'dialogueSpec', None), getattr(tail, 'dialogue', None))
            if not tail_action and not tail_dlg:
                issues.append(
                    L5GateIssue(
                        id=f'c1-hooktail-{seg.id}',
                        chain='chain1_narrative',
                        severity='warning',
                        code='l3_hook_turn_not_at_tail',
                        segmentId=seg.id,
                        shotId=tail.number,
                        message=(
                            f"Tail shot {tail.number} of this {seg.function} beat lacks a clear action landing or spoken hook."
                            if is_en
                            else f"{seg.function}段落尾镜 {tail.number} 缺少明确的动作落点或台词钩子。"
                        ),
                        suggestion=(
                            'Place the key reveal or cliffhanger cut point on the final shot of this segment.'
                            if is_en
                            else '建议将关键反转或悬念切点压在本段最后一镜。'
                        ),
                    )
                )

    issues.extend(check_shot_pov_angle_consistency(scenes, assets_by_key, locale=locale))

    by_group_for_rhythm: list[tuple[str, list[Any]]] = (
        [(seg.id, shots_by_segment.get(seg.id, [])) for seg in l3_segments]
        if l3_segments
        else [(f'scene_{idx}', list(sc.shots)) for idx, sc in enumerate(scenes, 1)]
    )
    for grp_id, grp_shots in by_group_for_rhythm:
        for run_size, group in groupby(grp_shots, key=_extract_shot_size_prefix):
            if not run_size:
                continue
            run_ids = [shot.number for shot in group]
            if len(run_ids) >= 3:
                issues.append(
                    L5GateIssue(
                        id=f"c1-samesize-{grp_id}-{run_ids[0]}",
                        chain='chain1_narrative',
                        severity='warning',
                        code='l4_same_shot_size_run',
                        segmentId=grp_id if 'seg' in grp_id else None,
                        shotId=run_ids[0],
                        message=(
                            f"{len(run_ids)} consecutive shots ({', '.join(run_ids)}) repeat shot size '{run_size}'."
                            if is_en
                            else f"连续 {len(run_ids)} 镜（{'、'.join(run_ids)}）重复使用同一景别「{run_size}」，易产生视觉疲劳。"
                        ),
                        suggestion=(
                            'Alternate framing scale (e.g. insert a close-up reaction or wider two-shot).'
                            if is_en
                            else '建议穿插特写反应镜或双人中景拉开景别层次。'
                        ),
                    )
                )

    has_core_field_defect = False
    missing_dialogue_count = 0

    for _, _, sh in all_shots:
        ff_txt = (getattr(sh, 'firstFrame', None) or getattr(sh, 'visualPrompt', None) or '').strip()
        act_txt = (getattr(sh, 'actionAndLanding', None) or getattr(sh, 'motionPrompt', None) or '').strip()
        if not ff_txt:
            has_core_field_defect = True
            issues.append(
                L5GateIssue(
                    id=f'c1-noff-{sh.number}',
                    chain='chain1_narrative',
                    severity='warning',
                    code='l4_missing_first_frame',
                    shotId=sh.number,
                    segmentId=getattr(sh, 'segmentId', None),
                    message=(
                        f"Shot {sh.number} is missing a non-empty opening composition."
                        if is_en
                        else f"镜头 {sh.number} 缺少非空的起始静帧画面构图（未做后台假文本伪造）。"
                    ),
                    suggestion=(
                        'Fill in the t=0 opening composition or click Re-break Segment for this beat.'
                        if is_en
                        else '请直接填写该镜 t=0 起始画面构图，或点击所属片段「重拆本段」定向重修。'
                    ),
                    actionKind='rebreak_segment' if getattr(sh, 'segmentId', None) else None,
                    actionParams={'segmentId': getattr(sh, 'segmentId')} if getattr(sh, 'segmentId', None) else {},
                )
            )
        if not act_txt:
            has_core_field_defect = True
            issues.append(
                L5GateIssue(
                    id=f'c1-noact-{sh.number}',
                    chain='chain1_narrative',
                    severity='warning',
                    code='l4_missing_action_landing',
                    shotId=sh.number,
                    segmentId=getattr(sh, 'segmentId', None),
                    message=(
                        f"Shot {sh.number} is missing an action progression and landing pose."
                        if is_en
                        else f"镜头 {sh.number} 缺少动作推进与切点落定（未做后台假文本伪造）。"
                    ),
                    suggestion=(
                        'Describe the core subject movement and landing pose, or re-break this segment.'
                        if is_en
                        else '请补充单一核心动作与切点落定姿态，或点击所属片段「重拆本段」。'
                    ),
                    actionKind='rebreak_segment' if getattr(sh, 'segmentId', None) else None,
                    actionParams={'segmentId': getattr(sh, 'segmentId')} if getattr(sh, 'segmentId', None) else {},
                )
            )
        if ff_txt and (ff_txt != static_opening_frame(ff_txt, sh.shotProse) or ff_txt == act_txt):
            issues.append(
                L5GateIssue(
                    id=f'c1-nocausal-{sh.number}',
                    chain='chain1_narrative',
                    severity='blocker' if sh.shotProse else 'warning',
                    code='l4_no_causal_progression',
                    shotId=sh.number,
                    segmentId=getattr(sh, 'segmentId', None),
                    message=(
                        f"Shot {sh.number} has identical firstFrame and actionAndLanding without t=0 -> landing progression."
                        if is_en
                        else f"镜头 {sh.number} 的起始静帧与动作落点完全雷同，缺乏从起幅到落幅的因果推进。"
                    ),
                    suggestion=(
                        'Keep t=0 static setup in firstFrame and put the subsequent movement + landing in actionAndLanding.'
                        if is_en
                        else '建议将 t=0 静态构图留在起始画面，将后续动作变化与停稳落点写入动作与落点。'
                    ),
                )
            )

        cam_move = getattr(sh, 'cameraMove', None)
        if _is_bare_vague_camera_move(cam_move):
            issues.append(
                L5GateIssue(
                    id=f'c1-vaguecam-{sh.number}',
                    chain='chain1_narrative',
                    severity='warning',
                    code='l4_vague_camera_move',
                    shotId=sh.number,
                    segmentId=getattr(sh, 'segmentId', None),
                    message=(
                        f"Shot {sh.number} uses bare camera move '{cam_move}' without start -> target trajectory."
                        if is_en
                        else f"镜头 {sh.number} 运镜「{cam_move}」过于笼统，缺少起止锚点轨迹。"
                    ),
                    suggestion=(
                        "Specify trajectory such as 'slow push-in from desk edge to eyes' or 'fixed'."
                        if is_en
                        else '建议写明起止轨迹（如「从桌面缓推至双眼」）或改为「固定」。'
                    ),
                )
            )
        if act_txt and sh.durationMs <= 2500 and len([p for p in re.split(r'[。；;！!]+', act_txt) if p.strip()]) >= 3:
            issues.append(
                L5GateIssue(
                    id=f'c1-overload-{sh.number}',
                    chain='chain1_narrative',
                    severity='warning',
                    code='l4_compound_verbs_overload',
                    shotId=sh.number,
                    segmentId=getattr(sh, 'segmentId', None),
                    message=(
                        f"Fast {sh.durationMs / 1000:.1f}s shot {sh.number} packs 3+ sequential action sentences."
                        if is_en
                        else f"{sh.durationMs / 1000:.1f}s 快切镜 {sh.number} 塞入了 3 句以上连续动作，单镜动作过载。"
                    ),
                    suggestion=(
                        'Keep a single core action verb + landing pose, or split into two fast cuts.'
                        if is_en
                        else '建议保留单一核心动作与落点定格，或拆分为两镜快切。'
                    ),
                )
            )

    ordered_shots = [sh for _, _, sh in all_shots]
    missing_sources = uncovered_beats(
        getattr(plan, 'expectedBeatSources', ()), [source for sh in ordered_shots for source in sh.sources]
    )
    if missing_sources:
        locations = ', '.join(src.locator for src in missing_sources[:8])
        issues.append(L5GateIssue(
            id='c1-source-coverage', chain='chain1_narrative', auditPass='pass1_information',
            severity='blocker', code='l4_source_beat_coverage',
            message=(f'Source beats are missing or out of order at {locations}.'
                     if is_en else f'原文 {locations} 的节拍遗漏或顺序有误。'),
            suggestion=('Check the action and dialogue order against the source.'
                        if is_en else '请对照原文核对动作与对白顺序。'),
        ))

    expected_lines = getattr(plan, 'expectedSpokenLines', ())
    if expected_lines or getattr(plan, 'expectedBeatSources', ()):
        defects = storyboard_dialogue_defects(expected_lines, ordered_shots, assets_by_key)
        for index, (code, speaker, line) in enumerate(defects):
            quote = f'{speaker} “{line[:48]}”'.strip()
            if code == 'l4_missing_or_altered_dialogue':
                missing_dialogue_count += 1
                message = (f'Missing or changed speaker or line for {quote}.' if is_en
                           else f'台词 {quote} 遗漏、内容改动或说话主体不符。')
            elif code == 'l4_unexpected_dialogue':
                message = f'The script has no matching turn for {quote}.' if is_en else f'原文没有与 {quote} 对应的发言。'
            elif code == 'l4_dialogue_order_inverted':
                message = f'{quote} is out of script order.' if is_en else f'台词 {quote} 与剧本先后顺序不一致。'
            else:
                message = f'{quote} is staged too many times.' if is_en else f'台词 {quote} 重复编排。'
            issues.append(L5GateIssue(
                id=f'c1-dialogue-{index}', chain='chain1_narrative', auditPass='pass1_information',
                severity='blocker', code=code, message=message,
                suggestion=('Restore the source speaker, words and turn order.'
                            if is_en else '请按原文恢复说话主体、台词与顺序。'),
            ))

    prop_locks, location_conflicts = prop_continuity(plan, locale=locale)
    display_numbers = {effective_shot_key(sh, i): sh.number for i, (_, _, sh) in enumerate(all_shots, 1)}
    for index, (shot_key, key, message) in enumerate(location_conflicts):
        issues.append(L5GateIssue(
            id=f'c2-location-{index}', chain='chain2_asset', auditPass='pass1_information',
            code='l5_prop_location_conflict', severity='blocker', shotId=display_numbers[shot_key],
            assetKey=key, message=message,
            suggestion=('Keep the last visible placement or stage the move before the change.'
                        if is_en else '延续上镜落点，或先补足改变持有者或位置的动作。'),
        ))
    unregistered_by_token: dict[str, list[Shot]] = {}

    for _, _, sh in all_shots:
        tokens = [
            *(ref.assetKey for ref in sh.subjectRefs), *sh.counterpartRefs,
            sh.environmentRef.assetKey if sh.environmentRef else None,
            *(ref.assetKey for ref in sh.propStateRefs),
            sh.dialogueSpec.speakerRef if sh.dialogueSpec else None,
            *sh.characterKeys, sh.sceneKey, *sh.propKeys, sh.dominantSubjectKey,
            *(key for move in sh.propTransitions for key in (move.assetKey, move.holderRef)),
            *_prose_asset_tokens(sh, known_keys),
        ]
        for token in tokens:
            if not token:
                continue
            clean = strip_at_prefix(token, known_keys)
            if clean.startswith('unregistered:'):
                clean = clean.partition(':')[2].strip()
            elif clean in assets_by_key:
                continue
            if clean and clean.lower() not in assets_by_norm_name:
                affected = unregistered_by_token.setdefault(clean, [])
                if not affected or affected[-1] is not sh:
                    affected.append(sh)

    _STATIC_CAM_SET = {'', '固定', '静止', '定机', '固定机位', 'fixed', 'static', 'locked', 'none'}
    _TRANSITION_CUE_RE = re.compile(
        r'(?:移步|走出|走进|穿过|转入|转至|来到|离开|推门进入|跨入|step\s+into|walk\s+into|enter|leave|move\s+to)',
        re.IGNORECASE,
    )
    _DEFAULT_STATE_KEYS = {'', 'default', 'initial', 'base', '常态', '初始'}

    def _resolved_shot_scene_key(shot_obj: Any) -> str:
        env_obj = getattr(shot_obj, 'environmentRef', None)
        if env_obj is not None and getattr(env_obj, 'assetKey', None):
            return strip_at_prefix(env_obj.assetKey, known_keys)
        return strip_at_prefix(getattr(shot_obj, 'sceneKey', None) or '', known_keys)

    def _human_asset_name(raw_k: str) -> str:
        ck = strip_at_prefix(raw_k, known_keys)
        found = assets_by_key.get(ck)
        return found.name if (found and found.name) else ck

    for sc_obj in scenes:
        sc_shots = list(getattr(sc_obj, 'shots', ()) or ())
        for idx_adj, sh_curr in enumerate(sc_shots):
            curr_sc_key = _resolved_shot_scene_key(sh_curr)
            if not curr_sc_key:
                has_core_field_defect = True
                issues.append(
                    L5GateIssue(
                        id=f'c2-noscene-{sh_curr.number}',
                        chain='chain2_asset',
                        severity='warning',
                        code='l4_missing_scene_anchor',
                        shotId=sh_curr.number,
                        segmentId=getattr(sh_curr, 'segmentId', None),
                        message=(
                            f"Shot {sh_curr.number} is missing a scene location anchor."
                            if is_en
                            else f"镜头 {sh_curr.number} 未绑定所属场景设定，生图时易出现空间漂移。"
                        ),
                        suggestion=(
                            'Bind the registered scene location on this shot.'
                            if is_en
                            else '请为该镜关联所属场次的场景设定卡。'
                        ),
                    )
                )
            if idx_adj == 0:
                continue
            sh_prev = sc_shots[idx_adj - 1]
            prev_sc_key = _resolved_shot_scene_key(sh_prev)

            if (
                prev_sc_key
                and curr_sc_key
                and prev_sc_key != curr_sc_key
                and prev_sc_key in assets_by_key
                and curr_sc_key in assets_by_key
            ):
                bridge_txt = f"{getattr(sh_curr, 'continuityFromPrev', '') or ''} {getattr(sh_curr, 'actionAndLanding', '') or ''} {getattr(sh_prev, 'actionAndLanding', '') or ''}"
                if not _TRANSITION_CUE_RE.search(bridge_txt):
                    prev_sc_label = _human_asset_name(prev_sc_key)
                    curr_sc_label = _human_asset_name(curr_sc_key)
                    issues.append(
                        L5GateIssue(
                            id=f'c2-scjump-{sh_prev.number}-{sh_curr.number}',
                            chain='chain2_asset',
                            severity='warning',
                            code='l4_contradictory_scene_anchor',
                            shotId=sh_curr.number,
                            segmentId=getattr(sh_curr, 'segmentId', None),
                            message=(
                                f"Adjacent same-scene shots {sh_prev.number} -> {sh_curr.number} switch location from '{prev_sc_label}' to '{curr_sc_label}' without a transition cue."
                                if is_en
                                else f"同场相邻镜头 {sh_prev.number} → {sh_curr.number} 的场景从「{prev_sc_label}」突变为「{curr_sc_label}」，缺少移步过渡说明。"
                            ),
                            suggestion=(
                                'Unify the scene location within the same scene, or add a doorway transition.'
                                if is_en
                                else '建议统一同场内的场景关联，或补充跨空间移步过渡动作。'
                            ),
                        )
                    )

            prev_subjs = tuple(getattr(sh_prev, 'subjectRefs', ()) or ())
            curr_subjs = tuple(getattr(sh_curr, 'subjectRefs', ()) or ())
            prev_primary = strip_at_prefix(prev_subjs[0].assetKey, known_keys) if len(prev_subjs) == 1 else ''
            curr_primary = strip_at_prefix(curr_subjs[0].assetKey, known_keys) if len(curr_subjs) == 1 else ''
            prev_framing = (getattr(sh_prev, 'shotSizeAndAngle', None) or '').strip()
            curr_framing = (getattr(sh_curr, 'shotSizeAndAngle', None) or '').strip()
            prev_cam = (getattr(sh_prev, 'cameraMove', None) or '').strip().lower()
            curr_cam = (getattr(sh_curr, 'cameraMove', None) or '').strip().lower()
            if (
                prev_primary
                and prev_primary == curr_primary
                and len(getattr(sh_prev, 'counterpartRefs', ()) or ()) == 0
                and len(getattr(sh_curr, 'counterpartRefs', ()) or ()) == 0
                and prev_framing
                and prev_framing == curr_framing
                and prev_cam in _STATIC_CAM_SET
                and curr_cam in _STATIC_CAM_SET
            ):
                subj_label = _human_asset_name(curr_primary)
                issues.append(
                    L5GateIssue(
                        id=f'c2-jumpcut-{sh_prev.number}-{sh_curr.number}',
                        chain='chain2_asset',
                        severity='warning',
                        code='l4_unmotivated_static_jump_cut',
                        shotId=sh_curr.number,
                        segmentId=getattr(sh_curr, 'segmentId', None),
                        message=(
                            f"Adjacent shots {sh_prev.number} -> {sh_curr.number} keep '{subj_label}' in identical '{curr_framing}' with static camera (jump-cut risk)."
                            if is_en
                            else f"相邻镜头 {sh_prev.number} → {sh_curr.number} 对「{subj_label}」维持完全相同的「{curr_framing}」与固定机位，易产生无动机跳切。"
                        ),
                        suggestion=(
                            'Change shot scale/angle by >=30 degrees, add motivated camera movement, or merge the two shots.'
                            if is_en
                            else '建议调整景别/机位角度拉开反差，或将两镜合并为一镜连续表演。'
                        ),
                    )
                )

            prev_seg_id = getattr(sh_prev, 'segmentId', None)
            curr_seg_id = getattr(sh_curr, 'segmentId', None)
            if prev_seg_id and prev_seg_id == curr_seg_id:
                prev_states: dict[str, str] = {}
                for ref_obj in (*prev_subjs, *(getattr(sh_prev, 'propStateRefs', ()) or ())):
                    rk = strip_at_prefix(ref_obj.assetKey, known_keys)
                    sk = (ref_obj.stateKey or '').strip()
                    if rk and sk and sk.lower() not in _DEFAULT_STATE_KEYS:
                        prev_states[rk] = sk
                for ref_obj in (*curr_subjs, *(getattr(sh_curr, 'propStateRefs', ()) or ())):
                    rk = strip_at_prefix(ref_obj.assetKey, known_keys)
                    sk = (ref_obj.stateKey or '').strip()
                    if rk in prev_states and sk.lower() in {'initial', 'default', 'base', '常态', '初始'}:
                        asset_label = _human_asset_name(rk)
                        issues.append(
                            L5GateIssue(
                                id=f'c2-statedrop-{sh_prev.number}-{sh_curr.number}-{rk}',
                                chain='chain2_asset',
                                severity='warning',
                                code='l4_prop_or_state_continuity_drop',
                                shotId=sh_curr.number,
                                segmentId=curr_seg_id,
                                assetKey=rk,
                                message=(
                                    f"Same-segment shots {sh_prev.number} -> {sh_curr.number} revert '{asset_label}' back to its initial state after a state change."
                                    if is_en
                                    else f"同段落相邻镜头 {sh_prev.number} → {sh_curr.number} 中，「{asset_label}」在造型/状态变化后意外回退到了初始常态。"
                                ),
                                suggestion=(
                                    f"Keep '{asset_label}' in its updated state across continuous shots."
                                    if is_en
                                    else f"建议在连续镜头中保持「{asset_label}」变更后的造型/状态以维持连戏。"
                                ),
                            )
                        )

    for uname, affected in unregistered_by_token.items():
        affected_shot_ids = [sh.number for sh in affected]
        segments = {sh.segmentId for sh in affected}
        segment = next(iter(segments)) if len(segments) == 1 else None
        params = {'name': uname, 'shotIds': affected_shot_ids}
        if any(not targets[None, n] for n in affected_shot_ids):
            if all(sh.shotKey for sh in affected):
                params = {'name': uname, 'shotKeys': [sh.shotKey for sh in affected]}
            elif any(not targets.get((segment, n)) for n in affected_shot_ids):
                params = {}
        shots_preview = '、'.join(affected_shot_ids[:8]) + ('…' if len(affected_shot_ids) > 8 else '')
        shots_preview_en = ', '.join(affected_shot_ids[:8]) + ('…' if len(affected_shot_ids) > 8 else '')
        issues.append(
            L5GateIssue(
                id=f'c2-unreg-{uname}',
                chain='chain2_asset',
                severity='blocker',
                code='l2_unregistered_asset_ref',
                shotId=affected_shot_ids[0], segmentId=segment,
                assetKey=uname,
                message=(
                    f"Unregistered recurring character/asset '{uname}' is referenced in {len(affected_shot_ids)} shot(s) ({shots_preview_en}) without an L2 card."
                    if is_en
                    else f"未在 L2 建卡的角色/资产「{uname}」在 {len(affected_shot_ids)} 个镜头（{shots_preview}）中出场或开口。"
                ),
                suggestion=(
                    f"Register '{uname}' as an L2 character/asset card so cross-shot appearance stays locked."
                    if is_en
                    else f"请先为「{uname}」补建 L2 资产卡（锁定跨镜外观锚点）后再进入生图/生视频。"
                ),
                actionKind='register_l2_character' if params else None,
                actionParams=params,
            )
        )

    for asset in assets_by_key.values():
        if asset.kind == 'prop' and not should_admit_prop_to_registry(asset, plan.scenes):
            issues.append(
                L5GateIssue(
                    id=f'c2-untracked-prop-{asset.key}',
                    chain='chain2_asset',
                    auditPass='pass1_information',
                    severity='warning',
                    code='l2_untracked_single_use_prop',
                    assetKey=asset.key,
                    message=(
                        f"Prop '{asset.name}' is referenced in <= 1 shot with no state transitions, plot-critical flag, or foreshadowing tag."
                        if is_en
                        else f"道具卡「{asset.name}」仅在 <= 1 镜出现且无状态变体、关键线索标记或伏笔关联，建议仅保留跨镜复现或关键剧情道具。"
                    ),
                    suggestion=(
                        f"Mark '{asset.name}' as plot-critical / stateful if it is a key clue, or remove it from the asset registry."
                        if is_en
                        else f"若「{asset.name}」为关键线索请补充状态变体或关键标记，否则建议从设定池移除。"
                    ),
                    actionKind='remove_l2_asset',
                    actionParams={'assetKey': asset.key},
                )
            )

    if require_ready_anchors and snapshot is not None:
        docs_by_id = {d.id: d for d in snapshot.editorDocuments}
        items_by_id = {i.id: i for i in snapshot.canvasItems}
        for asset in assets_by_key.values():
            if asset.kind not in {'character', 'scene'}:
                continue
            has_ready_img = getattr(asset, 'existingAsset', None) is not None
            subj_id = getattr(asset, 'existingSubjectItemId', None)
            if not has_ready_img and subj_id and subj_id in items_by_id:
                s_item = items_by_id[subj_id]
                if getattr(s_item.binding, 'role', None) == 'editor':
                    s_doc = docs_by_id.get(s_item.binding.objectRef.id)
                    if s_doc is not None and s_doc.data.main is not None:
                        has_ready_img = True
            if not has_ready_img:
                issues.append(
                    L5GateIssue(
                        id=f'c2-noanchor-{asset.key}',
                        chain='chain2_asset',
                        severity='blocker',
                        code='l2_missing_anchor_media',
                        assetKey=asset.key,
                        message=(
                            f"L2 {asset.kind} '{asset.name}' ({asset.key}) has no ready anchor image yet."
                            if is_en
                            else f"L2 {'角色' if asset.kind == 'character' else '场景'}「{asset.name}」（{asset.key}）尚未就绪定妆/锚点参考图。"
                        ),
                        suggestion=(
                            'Generate or upload Stage 1 anchor image first before running Stage 2/3 shots.'
                            if is_en
                            else '请先在阶段 ① 生成或上传定妆/场景锚点图，再运行下游分镜。'
                        ),
                    )
                )

    blast = compute_storyboard_blast_radius(plan, snapshot)
    for stale_hit in blast.staleShots:
        ref_desc = '、'.join(f"「{r.assetName or r.assetKey}」v{r.pinnedRev}→v{r.currentRev}" for r in stale_hit.staleRefs)
        ref_desc_en = ', '.join(f"'{r.assetName or r.assetKey}' v{r.pinnedRev}->v{r.currentRev}" for r in stale_hit.staleRefs)
        issues.append(
            L5GateIssue(
                id=f'c2-stale-{stale_hit.shotId}',
                chain='chain2_asset',
                severity='warning',
                code='l2_pinned_revision_stale',
                shotId=stale_hit.shotId,
                segmentId=pin_segments.get((stale_hit.shotKey, stale_hit.shotId)),
                message=(
                    f"Shot {stale_hit.shotId} references updated asset snapshot(s): {ref_desc_en}."
                    if is_en
                    else f"镜头 {stale_hit.shotId} 关联的设定已更新（{ref_desc}），当前提示词仍绑定旧版快照。"
                ),
                suggestion=(
                    'Select this shot to refresh its @ID@vN binding when ready (no auto-billing).'
                    if is_en
                    else '可按需勾选该镜刷新 @ID@vN 编译提示词（不会自动扣费重跑）。'
                ),
                actionKind='refresh_pinned_revisions',
                actionParams={'shotId': stale_hit.shotId},
            )
        )

    speech_overflow_ids: list[str] = []
    fast_cut_shots: list[str] = []
    two_sec_shots: list[str] = []

    for i, (scene_index, _, sh) in enumerate(all_shots):
        dur_s = sh.durationMs / 1000.0
        following = all_shots[i + 1] if i + 1 < len(all_shots) else None
        if (max_clip_ms > SINGLE_SHOT_MAX_MS and following and following[0] == scene_index
                and not has_temporal_or_continuity_jump(sh, following[2])
                and is_reaction_lead_in(sh, following[2]) and not 1200 <= sh.durationMs <= 2000):
            issues.append(L5GateIssue(
                id=f'c3-reaction-{sh.number}', chain='chain3_timing', auditPass='pass2_rhythm',
                code='l5_silent_reaction_duration', severity='blocker', shotId=sh.number,
                message=(
                    f"Silent reaction {sh.number} lasts {dur_s:g}s, outside the 1.2–2s range."
                    if is_en else f"无对白微反应镜 {sh.number} 时长 {dur_s:g} 秒，超出 1.2–2 秒范围。"
                ),
                suggestion=(
                    'Keep the gesture brief and use the remaining time for movement or speech.'
                    if is_en else '缩短微反应，余量用于实质动作或连续对白。'
                ),
            ))
        if sh.durationMs < min_clip_ms:
            fast_cut_shots.append(sh.number)
            if sh.durationMs <= 2000:
                two_sec_shots.append(sh.number)
        if sh.durationMs > max_clip_ms:
            issues.append(
                L5GateIssue(
                    id=f'c3-maxclip-{sh.number}',
                    chain='chain3_timing',
                    severity='blocker',
                    code='l4_exceeds_max_clip_duration',
                    shotId=sh.number,
                    segmentId=getattr(sh, 'segmentId', None),
                    message=(
                        f"Shot {sh.number} cut duration {dur_s:.1f}s exceeds L1 single-clip ceiling {max_clip_ms / 1000:g}s."
                        if is_en
                        else f"镜头 {sh.number} 剪辑镜长 {dur_s:.1f}s 超过 L1 模型单镜上限 {max_clip_ms / 1000:g}s。"
                    ),
                    suggestion=(
                        f"Split shot {sh.number} into two beats <= {max_clip_ms / 1000:g}s each."
                        if is_en
                        else f"建议将该镜拆分为两个不超过 {max_clip_ms / 1000:g}s 的镜头节拍。"
                    ),
                )
            )

        pure_line = extract_pure_spoken_text(getattr(sh, 'dialogueSpec', None), getattr(sh, 'dialogue', None))
        if not pure_line and sh.durationMs >= 8000:
            issues.append(
                L5GateIssue(
                    id=f'c3-silenthold-{sh.number}',
                    chain='chain3_timing',
                    severity='warning',
                    code='l4_excessive_silent_hold',
                    shotId=sh.number,
                    segmentId=getattr(sh, 'segmentId', None),
                    message=(
                        f"Silent shot {sh.number} holds for {dur_s:.1f}s with zero dialogue, risking pacing drag."
                        if is_en
                        else f"无台词空镜/动作镜 {sh.number} 持续 {dur_s:.1f}s，在短剧节奏中偏拖沓。"
                    ),
                    suggestion=(
                        'Tighten this silent beat to 3-5s unless holding a major emotional reveal.'
                        if is_en
                        else '若非重大反转留白，建议将无台词镜头收紧至 3–5s。'
                    ),
                )
            )
        if pure_line:
            sentence_chunks = [s.strip() for s in re.findall(r'[^。！？!?；;]+[。！？!?；;]*', pure_line) if s.strip()]
            if (sh.durationMs >= 8000 and len(sentence_chunks) >= 2) or sh.durationMs >= 12000:
                issues.append(
                    L5GateIssue(
                        id=f'c3-monologue-{sh.number}',
                        chain='chain3_timing',
                        auditPass='pass2_rhythm',
                        severity='warning',
                        code='l4_monologue_shot_bloated',
                        shotId=sh.number,
                        segmentId=getattr(sh, 'segmentId', None),
                        message=(
                            f"Shot {sh.number} packs a {dur_s:.1f}s single-shot monologue, breaking multi-shot clip packing."
                            if is_en
                            else f"镜头 {sh.number} 将对白塞入 {dur_s:.1f}s 单镜独白，破坏多镜聚合节奏。"
                        ),
                        suggestion=(
                            'Split multi-sentence turns into 2-5.5s speaker / insert / listener-reaction sub-shots.'
                            if is_en
                            else '建议将多句台词拆分为 2–5.5s 的发言/细节特写/对手反应子镜以便聚合。'
                        ),
                    )
                )
            hanzi_cnt, en_cnt = count_spoken_units(pure_line)
            est_sec = (hanzi_cnt / 4.0) + (en_cnt / 2.5 if hanzi_cnt == 0 else 0.0)
            if hanzi_cnt > 0 and en_cnt > 0 and en_cnt >= 2:
                est_sec = (hanzi_cnt / 4.0) + (en_cnt / 3.0)
            comfortable_sec = (
                (hanzi_cnt / 3.6) + (en_cnt / 2.5 if hanzi_cnt == 0 else (en_cnt / 2.8 if en_cnt >= 2 else 0.0)) + 0.45
            )
            if est_sec > dur_s + 1e-6:
                speech_overflow_ids.append(sh.number)
                rec_ms = int(math.ceil(max(est_sec, comfortable_sec) * 2.0) * 500)
                issues.append(
                    L5GateIssue(
                        id=f'c3-speech-{sh.number}',
                        chain='chain3_timing',
                        severity='warning',
                        code='l4_dialogue_speech_rate_overflow',
                        shotId=sh.number,
                        segmentId=getattr(sh, 'segmentId', None),
                        message=(
                            f"Shot {sh.number}: {hanzi_cnt} spoken chars ({est_sec:.2f}s @ 4.0 chars/s) exceeds {dur_s:.1f}s cut duration."
                            if is_en
                            else f"镜头 {sh.number} 纯口播台词共 {hanzi_cnt} 字（按 4 字/秒需 {est_sec:.2f}s），超过当前 {dur_s:.1f}s 镜长。"
                        ),
                        suggestion=(
                            f"Extend shot {sh.number} to {rec_ms / 1000:.1f}s (cascades later timecodes) or trim {max(1, hanzi_cnt - int(dur_s * 4))} chars."
                            if is_en
                            else f"建议点选将该镜延长至 {rec_ms / 1000:.1f}s（后续时码自动顺延），或精简 {max(1, hanzi_cnt - int(dur_s * 4))} 个口播汉字。"
                        ),
                        actionKind='extend_shot_duration',
                        actionParams={'shotId': sh.number, 'recommendedDurationMs': rec_ms},
                    )
                )

    explicit_style_target = getattr(getattr(plan, 'style', None), 'targetEpisodeDurationSec', None)
    if explicit_style_target == 0 or (explicit_style_target is None and l1.targetEpisodeDurationSec == 0):
        target_ep_sec = 0
    else:
        raw_target = explicit_style_target if explicit_style_target is not None else (l1.targetEpisodeDurationSec or 90)
        target_ep_sec = max(15, int(raw_target))

    if target_ep_sec > 0:
        for seg in l3_segments:
            seg_shots = shots_by_segment.get(seg.id, [])
            if not seg_shots:
                continue
            actual_sec = sum(s.durationMs for s in seg_shots) / 1000.0
            seg_spoken_floor_sec = sum(
                (
                    int(math.ceil(((count_spoken_units(p)[0] / 3.5) + (count_spoken_units(p)[1] / 2.5 if count_spoken_units(p)[0] == 0 else 0.0) + 0.5) * 2.0) * 500)
                    if (p := extract_pure_spoken_text(getattr(s, 'dialogueSpec', None), getattr(s, 'dialogue', None)))
                    else 2500
                )
                for s in seg_shots
            ) / 1000.0
            if seg.budgetSec > 0 and actual_sec > max(seg.budgetSec * 1.20, seg_spoken_floor_sec + 2.0) + 1e-6:
                shot_range_label = (
                    f'{seg_shots[0].number}..{seg_shots[-1].number}'
                    if len(seg_shots) > 1
                    else seg_shots[0].number
                )
                issues.append(
                    L5GateIssue(
                        id=f'c3-budget-{seg.id}',
                        chain='chain3_timing',
                        severity='warning',
                        code='l3_segment_over_budget',
                        segmentId=seg.id,
                        shotId=seg_shots[0].number,
                        message=(
                            f"Shots {shot_range_label} run {actual_sec:.1f}s against {seg.budgetSec:.0f}s beat budget."
                            if is_en
                            else f"段落镜头 {shot_range_label} 当前共 {actual_sec:.1f}s，超出该段 {seg.budgetSec:.0f}s 节奏预算。"
                        ),
                        suggestion=(
                            'Tighten non-speech pauses or merge adjacent transition beats.'
                            if is_en
                            else '可收紧段内无台词停顿或合并相邻过渡镜。'
                        ),
                    )
                )

    for uniform, group in groupby(all_shots, key=lambda row: 3000 <= row[2].durationMs <= 4000):
        if not uniform:
            continue
        mid_run = [shot.number for _, _, shot in group]
        if len(mid_run) >= 5:
            issues.append(
                L5GateIssue(
                    id=f'c3-pptrhythm-{mid_run[0]}',
                    chain='chain3_timing',
                    severity='warning',
                    code='l4_uniform_ppt_pacing',
                    shotId=mid_run[0],
                    message=(
                        f"{len(mid_run)} consecutive shots ({mid_run[0]}..{mid_run[-1]}) stay in 3-4s uniform pacing."
                        if is_en
                        else f"连续 {len(mid_run)} 镜（{mid_run[0]}..{mid_run[-1]}）均停留在 3–4s 均匀时长，易显平淡。"
                    ),
                    suggestion=(
                        'Mix in a 2s fast impact cut or a 5s+ emotional hold for dramatic contrast.'
                        if is_en
                        else '建议在动作爆点插入 2s 快切，或在核心对峙留出 5s+ 情绪长停。'
                    ),
                )
            )

    total_ms = sum(sh.durationMs for _, _, sh in all_shots)
    actual_ep_sec = round(total_ms / 1000.0, 1)
    pure_spoken_total_sec = 0.0
    tightenable_total_ms = 0
    for _, _, sh in all_shots:
        pure_sp = extract_pure_spoken_text(getattr(sh, 'dialogueSpec', None), getattr(sh, 'dialogue', None))
        if pure_sp:
            hz_c, en_c = count_spoken_units(pure_sp)
            raw_sp_s = (hz_c / 3.5) + (en_c / 2.5)
            pure_spoken_total_sec += raw_sp_s
            sp_floor_ms = max(3500, int(math.ceil((raw_sp_s + 0.5) * 2.0) * 500))
            if sh.durationMs - sp_floor_ms >= 1500:
                tightenable_total_ms += (sh.durationMs - sp_floor_ms)
        else:
            if sh.durationMs - 2500 >= 1500:
                tightenable_total_ms += (sh.durationMs - 2500)
    spoken_dialogue_floor_sec = round(pure_spoken_total_sec, 1)
    spoken_floor_total_ms = int(round(spoken_dialogue_floor_sec * 1000))
    total_tightenable_sec = round(tightenable_total_ms / 1000.0, 1)

    episode_over_budget = bool(target_ep_sec > 0 and actual_ep_sec > target_ep_sec * 1.20 + 1e-6)
    excess_sec = round(max(0.0, actual_ep_sec - target_ep_sec), 1) if episode_over_budget else 0.0
    over_budget_pct = (
        round(((actual_ep_sec - target_ep_sec) / float(target_ep_sec)) * 100.0, 1)
        if episode_over_budget and target_ep_sec > 0
        else 0.0
    )
    trim_proposals: tuple[StoryboardTrimProposal, ...] = ()
    if episode_over_budget:
        trim_proposals = build_episode_trim_proposals(
            plan,
            target_sec=target_ep_sec,
            actual_sec=actual_ep_sec,
            max_clip_ms=max_clip_ms,
            locale=locale,
        )
        prop_saved = round(sum(p.savedSec for p in trim_proposals), 1)
        floor_notice = (
            (
                f" Verbatim dialogue reading floor requires ~{format_mm_ss(spoken_floor_total_ms)} ({spoken_dialogue_floor_sec:.1f}s); switch target duration or trim script lines if still above target after tightening."
                if is_en
                else f" 原句台词与基本动作底线共需约 {format_mm_ss(spoken_floor_total_ms)}（{spoken_dialogue_floor_sec:.1f}s）；收紧留白后若仍超标，可调整目标时长或删减剧本台词。"
            )
            if spoken_dialogue_floor_sec > target_ep_sec
            else ''
        )
        issues.insert(
            0,
            L5GateIssue(
                id='c3-episode-over-budget',
                chain='chain3_timing',
                severity='warning',
                code='l1_episode_duration_over_budget',
                message=(
                    f"Episode runtime {actual_ep_sec:.1f}s ({format_mm_ss(total_ms)}) exceeds target {target_ep_sec}s ({format_mm_ss(target_ep_sec * 1000)}) by +{over_budget_pct:.1f}% (+{excess_sec:.1f}s).{floor_notice}"
                    if is_en
                    else f"全集总时长 {actual_ep_sec:.1f}s（{format_mm_ss(total_ms)}）超出目标时长 {target_ep_sec}s（{format_mm_ss(target_ep_sec * 1000)}）+{over_budget_pct:.1f}%（+{excess_sec:.1f}s）。{floor_notice}"
                ),
                suggestion=(
                    f"Tighten non-speech holds (up to -{prop_saved:.1f}s) or adjust the episode target duration."
                    if is_en
                    else f"可一键收紧多余留白（预计可省 -{prop_saved:.1f}s）或调整单集目标时长。"
                ),
                actionKind='review_trim_proposals',
                actionParams={
                    'targetDurationSec': target_ep_sec,
                    'actualDurationSec': actual_ep_sec,
                    'spokenDialogueFloorSec': spoken_dialogue_floor_sec,
                    'totalTightenableSec': total_tightenable_sec,
                    'excessSec': excess_sec,
                    'overBudgetPct': over_budget_pct,
                },
            ),
        )

    blockers = sum(1 for it in issues if it.severity == 'blocker')
    warnings = sum(1 for it in issues if it.severity == 'warning')
    quality_passed = (
        blockers == 0
        and not has_core_field_defect
        and missing_dialogue_count == 0
        and not episode_over_budget
    )
    if planned_clips is None:
        planned_clips = plan_capability_clips(plan, capabilities) if scenes else ()
    anchor_recon = (
        reconcile_clip_anchors(plan, planned_clips, snapshot=snapshot)
        if planned_clips
        else None
    )

    plants_by_pair: dict[str, list[tuple[int, Any]]] = {}
    payoffs_by_pair: dict[str, list[tuple[int, Any]]] = {}
    for ord_idx, (_, _, sh) in enumerate(all_shots):
        ftag = getattr(sh, 'foreshadowingTag', None)
        if ftag is None:
            continue
        pair_id = ftag.pairId.strip()
        if ftag.role == 'plant':
            plants_by_pair.setdefault(pair_id, []).append((ord_idx, sh))
            plant_rank = framing_scale_rank(sh)
            plant_ov = (getattr(sh, 'overlayText', None) or '').strip()
            if (plant_rank is not None and plant_rank >= 5) or (plant_ov and not getattr(sh, 'overlayContinueFromPrev', False)):
                issues.append(
                    L5GateIssue(
                        id=f'p1-plant-overexposed-{pair_id}-{sh.number}',
                        chain='chain1_narrative',
                        auditPass='pass1_information',
                        severity='warning',
                        code='l4_foreshadowing_overexposed_plant',
                        shotId=sh.number,
                        message=(
                            f"Foreshadowing plant '{pair_id}' on shot {sh.number} uses a smash close-up or explanatory caption instead of embedding naturally in medium action."
                            if is_en
                            else f"伏笔埋设「{pair_id}」（镜头 {sh.number}）使用了怼脸特写或解释性花字，违背自然带过的中景动作埋设原则。"
                        ),
                        suggestion=(
                            'Frame the first plant naturally inside medium-scale everyday action without explanatory supers.'
                            if is_en
                            else '建议将首次伏笔埋设改为中景日常动作顺带入画，去除怼脸特写与解释性屏幕字。'
                        ),
                    )
                )
        elif ftag.role == 'payoff':
            payoffs_by_pair.setdefault(pair_id, []).append((ord_idx, sh))

    for pair_id in sorted(set(plants_by_pair) | set(payoffs_by_pair)):
        p_list = plants_by_pair.get(pair_id, [])
        r_list = payoffs_by_pair.get(pair_id, [])
        if p_list and not r_list:
            sh_p = p_list[0][1]
            issues.append(
                L5GateIssue(
                    id=f'p1-foreshadow-nopayoff-{pair_id}',
                    chain='chain1_narrative',
                    auditPass='pass1_information',
                    severity='warning',
                    code='l4_foreshadowing_unpaired',
                    shotId=sh_p.number,
                    message=(
                        f"Foreshadowing plant '{pair_id}' on shot {sh_p.number} has no matching payoff shot."
                        if is_en
                        else f"镜头 {sh_p.number} 埋设的伏笔「{pair_id}」在本集内缺少对应的回收镜头（payoff）。"
                    ),
                    suggestion=(
                        'Add a payoff tag on the callback shot or remove the orphan plant.'
                        if is_en
                        else '请在回收动作镜标注对应 payoff，或清理未兑现的孤立伏笔。'
                    ),
                )
            )
        elif r_list and not p_list:
            sh_r = r_list[0][1]
            issues.append(
                L5GateIssue(
                    id=f'p1-foreshadow-noplant-{pair_id}',
                    chain='chain1_narrative',
                    auditPass='pass1_information',
                    severity='warning',
                    code='l4_foreshadowing_unpaired',
                    shotId=sh_r.number,
                    message=(
                        f"Foreshadowing payoff '{pair_id}' on shot {sh_r.number} has no preceding plant shot."
                        if is_en
                        else f"镜头 {sh_r.number} 标注的伏笔回收「{pair_id}」缺少前置埋设镜头（plant）。"
                    ),
                    suggestion=(
                        'Embed a natural medium-shot plant earlier in the episode before this payoff.'
                        if is_en
                        else '请在前序日常动作镜中补入自然的中景前置埋设。'
                    ),
                )
            )
        elif p_list and r_list and r_list[0][0] <= p_list[0][0]:
            sh_r = r_list[0][1]
            issues.append(
                L5GateIssue(
                    id=f'p1-foreshadow-order-{pair_id}',
                    chain='chain1_narrative',
                    auditPass='pass1_information',
                    severity='warning',
                    code='l4_foreshadowing_unpaired',
                    shotId=sh_r.number,
                    message=(
                        f"Foreshadowing payoff '{pair_id}' ({sh_r.number}) occurs before or on its plant ({p_list[0][1].number})."
                        if is_en
                        else f"伏笔「{pair_id}」的回收镜（{sh_r.number}）出现在埋设镜（{p_list[0][1].number}）之前或同镜。"
                    ),
                    suggestion=(
                        'Ensure plant precedes payoff in chronological playback order.'
                        if is_en
                        else '请确保伏笔埋设（plant）在播放时序上早于回收（payoff）。'
                    ),
                )
            )

    has_explicit_tension = any(getattr(sh, 'tensionIntensity', None) is not None for _, _, sh in all_shots)
    if has_explicit_tension and len(all_shots) >= 4:
        shot_intensities = [
            int(getattr(sh, 'tensionIntensity') if getattr(sh, 'tensionIntensity', None) is not None else 5)
            for _, _, sh in all_shots
        ]
        acc_open_ms = 0
        open_window_vals: list[int] = []
        for (_, _, sh), val in zip(all_shots, shot_intensities):
            open_window_vals.append(val)
            acc_open_ms += sh.durationMs
            if acc_open_ms >= 15000 and len(open_window_vals) >= 2:
                break
        if (plan.l3Segments and plan.l3Segments[0].function in {'hook', '钩子'}
                and max(open_window_vals) <= open_window_vals[0] and max(open_window_vals) < 6):
            issues.append(
                L5GateIssue(
                    id='p2-curve-flat-opening',
                    chain='chain3_timing',
                    auditPass='pass2_rhythm',
                    severity='warning',
                    code='l4_curve_flat_opening',
                    shotId=all_shots[0][2].number,
                    message=(
                        'Opening ~15s tension curve stays flat and below hook threshold (<6) without rising momentum.'
                        if is_en
                        else '开场前 15s 张力曲线平缓且低于抓人阈值（<6），缺乏起势抬升斜率。'
                    ),
                    suggestion=(
                        'Raise conflict or anomaly stakes within the opening 15 seconds.'
                        if is_en
                        else '建议在前 15s 内借异常动作或正面冲突拉升起势斜率。'
                    ),
                )
            )

        peak_indices = [i for i, v in enumerate(shot_intensities) if v >= 8]
        expects_peak = any(seg.segmentArchetype == 'climax' for seg in plan.l3Segments) or any(
            sh.segmentArchetype == 'climax' for _, _, sh in all_shots
        )
        if expects_peak and not peak_indices:
            issues.append(
                L5GateIssue(
                    id='p2-curve-no-peak',
                    chain='chain3_timing',
                    auditPass='pass2_rhythm',
                    severity='warning',
                    code='l4_curve_missing_peak',
                    shotId=all_shots[-1][2].number,
                    message=(
                        f'Episode tension curve never reaches a climax peak >= 8 (max={max(shot_intensities)}).'
                        if is_en
                        else f'本集张力曲线缺少 >= 8 的高潮峰值（当前最高 {max(shot_intensities)}）。'
                    ),
                    suggestion=(
                        'Check the intensity of the planned climax against its staging.'
                        if is_en
                        else '请核对标记为高潮的节拍与实际画面强度。'
                    ),
                )
            )
        elif peak_indices:
            first_peak_idx = peak_indices[0]
            for idx in peak_indices[1:]:
                if idx != first_peak_idx + 1 or shot_intensities[idx] <= shot_intensities[first_peak_idx]:
                    break
                first_peak_idx = idx
            if first_peak_idx <= len(shot_intensities) - 3:
                peak_val = shot_intensities[first_peak_idx]
                trailing_min = min(shot_intensities[first_peak_idx + 1 : -1] or [peak_val])
                if peak_val - trailing_min < 2:
                    issues.append(
                        L5GateIssue(
                            id='p2-curve-no-breather',
                            chain='chain3_timing',
                            auditPass='pass2_rhythm',
                            severity='warning',
                            code='l4_curve_missing_breather',
                            shotId=all_shots[first_peak_idx + 1][2].number,
                            message=(
                                'Tension stays pinned near climax after the peak without a post-peak breather drop.'
                                if is_en
                                else '高潮峰值后持续顶格绷紧，缺少峰值后的气口回落换气（breather）。'
                            ),
                            suggestion=(
                                'Insert a quiet reaction or physical aftermath beat (drop >= 2 intensity points) before the ending hook.'
                                if is_en
                                else '建议在峰值后留一镜安静反应或余波气口（回落 >= 2 点）再拉起尾钩。'
                            ),
                        )
                    )

            for p_idx in peak_indices:
                peak_sh = all_shots[p_idx][2]
                adj_lows = [
                    all_shots[n_idx][2]
                    for n_idx in (p_idx - 1, p_idx + 1)
                    if 0 <= n_idx < len(all_shots) and shot_intensities[n_idx] <= 5
                ]
                for low_sh in adj_lows:
                    p_rank, l_rank = framing_scale_rank(peak_sh), framing_scale_rank(low_sh)
                    longer_dur = peak_sh.durationMs > low_sh.durationMs
                    tighter_scale = (p_rank is not None and l_rank is not None and p_rank > l_rank)
                    stronger_motion = _motion_rank(peak_sh) > _motion_rank(low_sh)
                    if not (longer_dur or tighter_scale or stronger_motion):
                        issues.append(
                            L5GateIssue(
                                id=f'p2-peaksyntax-{peak_sh.number}',
                                chain='chain3_timing',
                                auditPass='pass2_rhythm',
                                severity='warning',
                                code='l4_peak_syntax_unremarkable',
                                shotId=peak_sh.number,
                                message=(
                                    f"Peak shot {peak_sh.number} (intensity {shot_intensities[p_idx]}) does not escalate over adjacent transition {low_sh.number} in duration, tighter framing, or camera motion."
                                    if is_en
                                    else f"峰值镜 {peak_sh.number}（强度 {shot_intensities[p_idx]}）相比相邻过渡镜 {low_sh.number} 在镜长、景别收紧或运镜力度上未做任何升级。"
                                ),
                                suggestion=(
                                    'Escalate the peak beat via closer framing, longer dramatic hold, or purposeful camera push.'
                                    if is_en
                                    else '建议通过收紧景别（如切特写）、拉长情绪定格或果断推进运镜强化峰值视听句法。'
                                ),
                            )
                        )
                        break

        if plan.l3Segments and plan.l3Segments[-1].function in {'cliffhanger', '收尾钩'} and shot_intensities[-1] <= 3:
            issues.append(
                L5GateIssue(
                    id='p2-curve-flat-ending',
                    chain='chain3_timing',
                    auditPass='pass2_rhythm',
                    severity='warning',
                    code='l4_curve_flat_ending',
                    shotId=all_shots[-1][2].number,
                    message=(
                        f"Final shot {all_shots[-1][2].number} drops tension to {shot_intensities[-1]}/10 instead of holding a suspended ending."
                        if is_en
                        else f"尾镜 {all_shots[-1][2].number} 张力跌至 {shot_intensities[-1]}/10，未能留住未解悬念收尾。"
                    ),
                    suggestion=(
                        'Cut out on an unresolved glance, choice, or incoming threat (intensity >= 6).'
                        if is_en
                        else '建议在未决眼神、悬念动作或新威胁逼近处收刀（保持尾镜张力 >= 6）。'
                    ),
                )
            )

    if len(planned_clips) >= 3 and any(cp.isPackedMultiShot for cp in planned_clips):
        for last_sec, group in groupby(planned_clips, key=lambda clip: round(clip.durationMs / 1000)):
            eq_run = [clip.clipLabel for clip in group]
            if len(eq_run) >= 3:
                issues.append(
                    L5GateIssue(
                        id=f'p2-equalclips-{eq_run[0]}',
                        chain='chain3_timing',
                        auditPass='pass2_rhythm',
                        severity='warning',
                        code='l4_equal_clip_drumbeat_monotony',
                        message=(
                            f"{len(eq_run)} consecutive packed clips ({', '.join(eq_run)}) share identical {last_sec}s duration."
                            if is_en
                            else f"连续 {len(eq_run)} 个打包片段（{'、'.join(eq_run)}）时长均为 {last_sec}s，鼓点缺乏长短呼吸变奏。"
                        ),
                        suggestion=(
                            'Vary breather vs climax clip durations so consecutive clips do not march at identical length.'
                            if is_en
                            else '建议拉开过渡片段与高潮片段的打包时长，避免连续 3 段等长鼓点。'
                        ),
                    )
                )

    has_explicit_motion_meta = any(
        getattr(sh, 'cameraMovementKind', None) is not None or getattr(sh, 'tensionIntensity', None) is not None
        for _, _, sh in all_shots
    )
    if has_explicit_motion_meta and len(all_shots) >= 4:
        moving_shots = [sh.number for _, _, sh in all_shots if infer_camera_movement_kind(sh) in {'single', 'compound'}]
        motion_ratio = len(moving_shots) / float(len(all_shots))
        if motion_ratio > 0.50 + 1e-6:
            pct = int(round(motion_ratio * 100))
            issues.append(
                L5GateIssue(
                    id='p2-mv-camera-ratio',
                    chain='chain3_timing',
                    auditPass='pass2_rhythm',
                    severity='warning',
                    code='l4_excessive_camera_motion_ratio',
                    shotId=moving_shots[0],
                    message=(
                        f"Moving-camera ratio is {pct}% ({len(moving_shots)}/{len(all_shots)} shots > 50% ceiling), risking restless MV-style drift."
                        if is_en
                        else f"全集运动镜头占比达 {pct}%（{len(moving_shots)}/{len(all_shots)} 镜 > 50% 红线），易产生 MV 式眩晕漂移。"
                    ),
                    suggestion=(
                        'Lock the camera on dialogue/reaction beats so moving shots stay <= 50%.'
                        if is_en
                        else '建议将常规对话与反应镜改为固定机位，把运动镜头占比控制在 50% 以内。'
                    ),
                )
            )
        for _, _, sh in all_shots:
            if infer_camera_movement_kind(sh) == 'compound':
                sh_int = getattr(sh, 'tensionIntensity', None)
                if sh_int is not None and sh_int < 8:
                    issues.append(
                        L5GateIssue(
                            id=f'p2-compound-offpeak-{sh.number}',
                            chain='chain3_timing',
                            auditPass='pass2_rhythm',
                            severity='warning',
                            code='l4_compound_move_off_peak',
                            shotId=sh.number,
                            message=(
                                f"Shot {sh.number} (intensity {sh_int}/10) uses a compound camera move outside a climax peak (<8)."
                                if is_en
                                else f"非高潮镜头 {sh.number}（强度 {sh_int}/10 < 8）使用了复合运镜，分散表演重心。"
                            ),
                            suggestion=(
                                'Reserve compound camera choreography strictly for climax peaks (intensity >= 8) and use static/single moves elsewhere.'
                                if is_en
                                else '复合运镜仅留给高潮峰值镜（强度 >= 8），常规节拍请改用固定或单一运镜。'
                            ),
                        )
                    )

    effective_state_map = resolve_state_effective_shot_map(plan)
    known_asset_keys = tuple(a.key for a in (getattr(plan, 'assets', ()) or ()))

    for cp_idx, cp in enumerate(planned_clips):
        if not getattr(cp, 'feasible', True) or getattr(cp, 'infeasibleReason', None):
            reason = getattr(cp, 'infeasibleReason', None) or 'duration_exceeds_max'
            issues.append(
                L5GateIssue(
                    id=f'p2-clip-infeasible-{cp.clipKey}',
                    chain='chain3_timing',
                    auditPass='pass2_rhythm',
                    severity='blocker',
                    code='l5_clip_duration_infeasible',
                    shotId=cp.shots[0].number,
                    message=(
                        (
                            f"Clip {cp.clipLabel} ({cp.durationMs}ms) has no legal model duration tier within [{capabilities.minDurationMs}, {capabilities.maxDurationMs}]ms."
                            if reason == 'no_supported_duration_tier'
                            else f"Clip {cp.clipLabel} ({cp.durationMs}ms) exceeds model maximum clip duration ({capabilities.maxDurationMs}ms)."
                        )
                        if is_en
                        else (
                            f"片段 {cp.clipLabel}（{cp.durationMs}ms）在模型可用时长档位 [{capabilities.minDurationMs}, {capabilities.maxDurationMs}]ms 内无合法交集。"
                            if reason == 'no_supported_duration_tier'
                            else f"片段 {cp.clipLabel}（{cp.durationMs}ms）超出模型单段时长上限（{capabilities.maxDurationMs}ms）。"
                        )
                    ),
                    suggestion=(
                        'Split this shot into shorter sub-shots or select a video model supporting the required duration.'
                        if is_en
                        else '请将该镜头拆分为更短的子镜头，或切换支持该时长区间的视频模型。'
                    ),
                )
            )
        if cp_idx > 0 and planned_clips[cp_idx - 1].sceneIndex == cp.sceneIndex:
            tail, head = planned_clips[cp_idx - 1].shots[-1], cp.shots[0]
            defect = cross_clip_cut_defect(tail, head)
            if defect:
                reaction = defect == 'l5_cross_clip_severed_reaction'
                issues.append(L5GateIssue(
                    id=f'p3-boundary-{cp.clipKey}', chain='chain3_timing', auditPass='pass3_immersion',
                    code=defect, severity='warning' if max_clip_ms <= 6000 else 'blocker', shotId=head.number,
                    message=(
                        (f"The cut between {tail.number} and {head.number} separates a gesture from its delivery."
                         if is_en else f"片段切点 {tail.number} → {head.number} 拆开了同一主体的起势与发言或动作。")
                        if reaction else
                        (f"The cut between {tail.number} and {head.number} repeats a similar close framing of the same subject."
                         if is_en else f"片段切点 {tail.number} → {head.number} 连续使用同一主体的相近近景，易产生跳切。")
                    ),
                    suggestion=(
                        ('Fold the gesture into the start of the next shot.'
                         if is_en else '将起势微反应融入下一镜开头。')
                        if reaction else
                        ('Switch the dominant subject or change framing by at least two sizes.'
                         if is_en else '切换主导主体或将相邻片段首尾景别拉开至少两级。')
                    ),
                ))
        if cp_idx > 0 and is_unbroken_speech_continuation(planned_clips[cp_idx - 1].shots[-1], cp.shots[0]):
            prev_cp = planned_clips[cp_idx - 1]
            prev_tail = prev_cp.shots[-1]
            prev_tail_line = (
                (prev_tail.dialogueSpec.line if prev_tail.dialogueSpec and prev_tail.dialogueSpec.line else prev_tail.dialogue)
                or ''
            ).strip()
            ended_complete_sentence = prev_tail_line.endswith(('。', '！', '？', '!', '?', '.'))
            carried_cnt = 1
            carried_ms = cp.shots[0].durationMs
            while carried_cnt < len(cp.shots) and is_unbroken_speech_continuation(
                cp.shots[carried_cnt - 1], cp.shots[carried_cnt]
            ):
                carried_ms += cp.shots[carried_cnt].durationMs
                carried_cnt += 1
            continuation = cp.shots[0].dialogueSpec
            clause_break = prev_tail_line.endswith(('，', ',', '、', '；', ';', '—', '…'))
            required_split = (
                max_clip_ms <= 6000
                or prev_cp.durationMs + carried_ms > max_clip_ms
                or len(prev_cp.shots) + carried_cnt > 5
            )
            if not (required_split and (ended_complete_sentence or clause_break or (continuation and continuation.isContinuation))):
                issues.append(
                    L5GateIssue(
                        id=f'p2-severed-dlg-{cp.clipKey}',
                        chain='chain3_timing',
                        auditPass='pass2_rhythm',
                        severity='blocker',
                        code='l5_cross_clip_severed_dialogue',
                        shotId=cp.shots[0].number,
                        message=(
                            f"Clip {cp.clipLabel} opens on continuation shot {cp.shots[0].number}, severing a spoken turn across two independent video clips."
                            if is_en
                            else f"片段 {cp.clipLabel} 以续说镜头 {cp.shots[0].number} 起头，单段台词被硬拆跨两段独立视频片段。"
                        ),
                        suggestion=(
                            'Keep all sub-shots of one spoken turn inside the same Multi-Shot Clip boundary.'
                            if is_en
                            else '请将同一句/同一轮对白的所有子镜头保持在同一多镜片段内，避免跨片断声。'
                        ),
                    )
                )

        premature_states: dict[str, set[tuple[str, str]]] = {}
        compiled_cp = compile_clip_prompts(plan, cp, locale=locale, premature_states=premature_states, prop_locks=prop_locks)
        clip_last_order = shot_order_tuple(cp.shots[-1].number, cp.sceneId)
        for shot_key, sh in zip(cp.subShotKeys, cp.shots):
            sh_ord = shot_order_tuple(sh.number, cp.sceneId) or clip_last_order
            if sh_ord is None:
                continue
            ref_pairs: list[tuple[str, str | None]] = []
            for sr in getattr(sh, 'subjectRefs', ()) or ():
                ak, pst, _ = parse_entity_token(sr.assetKey, known_keys=known_asset_keys)
                ref_pairs.append((ak, sr.stateKey or pst))
            env_r = getattr(sh, 'environmentRef', None)
            if env_r is not None:
                ak, pst, _ = parse_entity_token(env_r.assetKey, known_keys=known_asset_keys)
                ref_pairs.append((ak, env_r.stateKey or pst))
            for pr in getattr(sh, 'propStateRefs', ()) or ():
                ak, pst, _ = parse_entity_token(pr.assetKey, known_keys=known_asset_keys)
                ref_pairs.append((ak, pr.stateKey or pst))
            ref_pairs.extend(sorted(premature_states.get(shot_key, ())))
            for ak, sk in dict.fromkeys(ref_pairs):
                if not ak or not sk:
                    continue
                eff_ord = effective_state_map.get((ak, sk.strip()))
                if eff_ord is not None and eff_ord > sh_ord:
                    issues.append(
                        L5GateIssue(
                            id=f'p3-premature-state-{sh.number}-{ak}-{sk}',
                            chain='chain2_asset',
                            auditPass='pass3_immersion',
                            severity='blocker',
                            code='l5_premature_state_leak',
                            shotId=sh.number,
                            message=(
                                f"Shot {sh.number} references future state '{sk}' of '{ak}' before its causal event shot."
                                if is_en
                                else f"镜头 {sh.number} 提前引用了资产「{ak}」尚未发生的后续状态「{sk}」（违反状态变化即事件）。"
                            ),
                            suggestion=(
                                'Bind the base/prior state on earlier shots and activate this variant only from its causal event shot onward.'
                                if is_en
                                else '请在前置镜头绑定初态/前态，仅在触发该变化的事件镜头起启用变体状态。'
                            ),
                        )
                    )

        if cp.isPackedMultiShot:
            for s_idx in range(len(cp.shots) - 1):
                sa, sb = cp.shots[s_idx], cp.shots[s_idx + 1]
                ra, rb = framing_scale_rank(sa), framing_scale_rank(sb)
                if ra is not None and rb is not None and abs(ra - rb) < 1 and getattr(sa, 'shotSizeAndAngle', None) == getattr(sb, 'shotSizeAndAngle', None):
                    issues.append(
                        L5GateIssue(
                            id=f'p3-intraclip-scale-{cp.clipKey}-{sb.number}',
                            chain='chain1_narrative',
                            auditPass='pass3_immersion',
                            severity='warning',
                            code='l4_intra_clip_flat_scale',
                            shotId=sb.number,
                            message=(
                                f"Adjacent sub-shots {sa.number} -> {sb.number} inside clip {cp.clipLabel} keep identical framing scale without a >= 1-step scale jump."
                                if is_en
                                else f"多镜片段 {cp.clipLabel} 内相邻子分镜 {sa.number} → {sb.number} 景别与机位无级差变化（需至少跳 1 级景别或换轴）。"
                            ),
                            suggestion=(
                                'Step framing scale by >= 1 level (e.g. Medium -> Close-up) across sub-shot cuts inside a multi-shot clip.'
                                if is_en
                                else '建议在同一多镜片段内切镜时拉开至少 1 级景别差（如中景切近景/特写）。'
                            ),
                        )
                    )
        if compiled_cp.l4VideoBlock not in compiled_cp.videoPrompt or compiled_cp.l2Block not in compiled_cp.videoPrompt:
            issues.append(L5GateIssue(
                id=f'p3-visual-length-{cp.clipKey}', chain='chain3_timing', auditPass='pass3_immersion',
                code='l5_truncated_visual_direction', severity='blocker', shotId=cp.shots[0].number,
                message=(
                    'The shot descriptions exceed the prompt limit after reserving space for audio.'
                    if is_en else '保留声音要求后，画面描述超出提示词长度限制。'
                ),
                suggestion=(
                    'Shorten the visual description or split the clip at a change of subject.'
                    if is_en else '请精简画面描述，或在主导主体切换处拆段。'
                ),
            ))
        leaked_tokens = lint_clean_room_prompt_leaks(compiled_cp.videoPrompt, plan=plan, shots=cp.shots)
        if leaked_tokens:
            scene_prefix_leaks = [t for t in leaked_tokens if t.startswith('scenePrefixLeak:')]
            stutter_leaks = [t for t in leaked_tokens if t.startswith('adjacentStutter:')]
            other_leaks = [t for t in leaked_tokens if t not in scene_prefix_leaks and t not in stutter_leaks]
            if scene_prefix_leaks:
                issues.append(
                    L5GateIssue(
                        id=f'p3-sceneprefix-{cp.clipKey}',
                        chain='chain2_asset',
                        auditPass='pass3_immersion',
                        severity='warning',
                        code='l5_scene_prefix_leak',
                        shotId=cp.shots[0].number,
                        message=(
                            f"Compiled prompt for {cp.clipLabel} leaked screenplay scene-number prefix: {', '.join(scene_prefix_leaks)}."
                            if is_en
                            else f"片段 {cp.clipLabel} 的画面提示词泄漏了剧本场次号前缀：{'、'.join(scene_prefix_leaks)}。"
                        ),
                        suggestion=(
                            'Strip scene numbers from visual entity names and keep them only in sceneId metadata.'
                            if is_en
                            else '请从视觉资产名称中剥离场次号前缀，仅保留纯空间地名。'
                        ),
                    )
                )
            if stutter_leaks:
                issues.append(
                    L5GateIssue(
                        id=f'p3-stutter-{cp.clipKey}',
                        chain='chain1_narrative',
                        auditPass='pass3_immersion',
                        severity='warning',
                        code='l5_adjacent_token_stutter',
                        shotId=cp.shots[0].number,
                        message=(
                            f"Compiled prompt for {cp.clipLabel} contains duplicated adjacent token stutter: {', '.join(stutter_leaks)}."
                            if is_en
                            else f"片段 {cp.clipLabel} 的提示词存在相邻重复词结巴：{'、'.join(stutter_leaks)}。"
                        ),
                        suggestion=(
                            'Deduplicate repeated nouns and plural markers in shot prose.'
                            if is_en
                            else '请清理镜内重复主语及重叠复数词缀。'
                        ),
                    )
                )
            if other_leaks:
                issues.append(
                    L5GateIssue(
                        id=f'p3-promptleak-{cp.clipKey}',
                        chain='chain1_narrative',
                        auditPass='pass3_immersion',
                        severity='warning',
                        code='l4_clean_room_meta_leak',
                        shotId=cp.shots[0].number,
                        message=(
                            f"Compiled prompt for {cp.clipLabel} leaked director metadata token(s): {', '.join(other_leaks)}."
                            if is_en
                            else f"片段 {cp.clipLabel} 的编译提示词泄漏了导演元信息词：{'、'.join(other_leaks)}。"
                        ),
                        suggestion=(
                            'Strip directorial methodology terms so only physical visual and diegetic audio facts enter video prompts.'
                            if is_en
                            else '请清理导演方法论元术语，仅保留可拍摄的物理画面与现场声音。'
                        ),
                    )
                )

    pass_counts = {'pass1_information': 0, 'pass2_rhythm': 0, 'pass3_immersion': 0}
    normalized_issues: list[L5GateIssue] = []
    _PASS1_CODES = {
        'l3_event_uncovered',
        'l4_missing_first_frame',
        'l4_missing_action_landing',
        'l4_missing_or_altered_dialogue',
        'l4_dialogue_order_inverted',
        'l2_unregistered_asset_ref',
        'l2_missing_anchor_media',
        'l2_clutter_prop_registered',
        'l4_foreshadowing_unpaired',
        'l4_foreshadowing_overexposed_plant',
    }
    _PASS3_CODES = {
        'l3_camera_word_leak',
        'l4_pov_angle_contradiction',
        'l4_same_shot_size_run',
        'l4_intra_clip_flat_scale',
        'l4_no_causal_progression',
        'l4_vague_camera_move',
        'l4_compound_verbs_overload',
        'l4_missing_scene_anchor',
        'l4_contradictory_scene_anchor',
        'l4_unmotivated_static_jump_cut',
        'l4_prop_or_state_continuity_drop',
        'l2_pinned_revision_stale',
        'l4_clean_room_meta_leak',
    }
    id_counts = Counter(it.id for it in issues)
    for index, it in enumerate(issues):
        if id_counts[it.id] > 1:
            it = it.model_copy(update={'id': f'{index}-{it.id}'[:160]})
        if it.actionKind in {'extend_shot_duration', 'refresh_pinned_revisions'} and not targets.get((it.segmentId, it.shotId)):
            it = it.model_copy(update={'actionKind': None, 'actionParams': {}})
        ap: L5AuditPassId = (
            it.auditPass
            if it.auditPass is not None
            else (
                'pass1_information'
                if it.code in _PASS1_CODES
                else 'pass3_immersion'
                if it.code in _PASS3_CODES
                else 'pass2_rhythm'
            )
        )
        pass_counts[ap] += 1
        normalized_issues.append(it if it.auditPass == ap else it.model_copy(update={'auditPass': ap}))

    blockers = sum(1 for it in normalized_issues if it.severity == 'blocker')
    warnings = sum(1 for it in normalized_issues if it.severity == 'warning')
    quality_passed = (
        blockers == 0
        and not has_core_field_defect
        and missing_dialogue_count == 0
        and not episode_over_budget
    )
    return L5GateChecklist(
        passed=(blockers == 0),
        qualityPassed=quality_passed,
        blockerCount=blockers,
        warningCount=warnings,
        fastCutTrimShotCount=len(fast_cut_shots),
        twoSecondFastCutCount=len(two_sec_shots),
        speechOverflowShotIds=tuple(speech_overflow_ids),
        unregisteredCharacterNames=tuple(unregistered_by_token.keys()),
        targetDurationSec=target_ep_sec,
        actualDurationSec=actual_ep_sec,
        spokenDialogueFloorSec=spoken_dialogue_floor_sec,
        totalTightenableSec=total_tightenable_sec,
        episodeOverBudget=episode_over_budget,
        overBudgetPct=over_budget_pct,
        excessSec=excess_sec,
        missingDialogueCount=missing_dialogue_count,
        trimProposals=trim_proposals,
        missingAnchors=(anchor_recon.missingAnchors if anchor_recon is not None else ()),
        auditPassCounts=pass_counts,
        items=tuple(normalized_issues),
    )


def build_episode_trim_proposals(
    plan: Any,
    *,
    target_sec: int,
    actual_sec: float,
    max_clip_ms: int | None = None,
    locale: str = 'zh-CN',
) -> tuple[StoryboardTrimProposal, ...]:
    """Generate ranked, non-mutating trim proposals when `actual_sec > target_sec * 1.20`."""
    _ = actual_sec
    max_clip_ms = max_clip_ms or storyboard_clip_bounds_ms(plan)[1]
    if target_sec <= 0:
        return ()
    is_en = locale == 'en-US'
    l3_by_id = {s.id: s for s in (getattr(plan, 'l3Segments', ()) or ())}
    candidates: list[tuple[int, float, StoryboardTrimProposal]] = []
    scenes, targets = _shot_targets(plan)
    used_shots: set[tuple[str | None, str]] = set()
    uncited = set(plan.expectedBeatSources)

    def _spoken_floor_ms(sh_obj: Any) -> int:
        pure = extract_pure_spoken_text(getattr(sh_obj, 'dialogueSpec', None), getattr(sh_obj, 'dialogue', None))
        if not pure:
            return 0
        hz, en_w = count_spoken_units(pure)
        sec = (hz / 3.5) + (en_w / 2.5) + 0.5
        return max(3500, int(math.ceil(sec * 2.0) * 500))

    for sc in scenes:
        sc_shots = list(getattr(sc, 'shots', ()) or ())
        for idx, sh in enumerate(sc_shots):
            first_citation = not uncited.isdisjoint(sh.sources)
            uncited.difference_update(sh.sources)
            spoken_ms = _spoken_floor_ms(sh)
            seg_id = getattr(sh, 'segmentId', None)
            seg_fn = getattr(l3_by_id.get(seg_id or ''), 'function', '') if seg_id else ''
            is_protected_boundary = (idx == 0 and seg_fn in {'钩子', 'hook'}) or (
                idx == len(sc_shots) - 1 and seg_fn in {'收尾钩', '反转', 'cliffhanger', 'reversal'}
            )
            if spoken_ms == 0 and len(sc_shots) >= 3 and not is_protected_boundary:
                if idx + 1 < len(sc_shots):
                    nb = sc_shots[idx + 1]
                    merged_ms = max(_spoken_floor_ms(nb), nb.durationMs, min(9000, nb.durationMs + 1000))
                    actual_saved = round((sh.durationMs + nb.durationMs - merged_ms) / 1000.0, 1)
                    if (seg_id == nb.segmentId and merged_ms <= max_clip_ms and actual_saved >= 1.5
                            and not (is_silent_reaction(sh) and is_silent_reaction(nb))):
                        candidates.append(
                            (
                                1,
                                -actual_saved,
                                StoryboardTrimProposal(
                                    id=f'trim-merge-silent-{targets[seg_id, sh.number]}',
                                    action='merge',
                                    shotNumbers=(sh.number, nb.number),
                                    segmentId=seg_id,
                                    savedSec=actual_saved,
                                    targetDurationMs=merged_ms,
                                    reason=(
                                        f"Shot {sh.number} ({sh.durationMs / 1000:.1f}s) is a non-dialogue establishing/transition beat before {nb.number}."
                                        if is_en
                                        else f"镜头 {sh.number}（{sh.durationMs / 1000:.1f}s）为无台词环境/过场反应镜，信息密度较低。"
                                    ),
                                    narrativeImpact=(
                                        f"Fold opening visual cue into {nb.number} ({merged_ms / 1000:.1f}s); preserves 100% of spoken lines."
                                        if is_en
                                        else f"将空间/动作起幅并入相邻镜 {nb.number}（合为 {merged_ms / 1000:.1f}s），保留全部口播台词零删减。"
                                    ),
                                ),
                            )
                        )
                elif sh.durationMs >= 3000 and not sh.propTransitions and not first_citation:
                    if seg_id and not any(prev.segmentId == seg_id for prev in sc_shots[:idx]):
                        continue
                    if not seg_id and l3_by_id:
                        continue
                    saved_del = round(sh.durationMs / 1000.0, 1)
                    candidates.append(
                        (
                            1,
                            -saved_del,
                            StoryboardTrimProposal(
                                id=f'trim-del-silent-{targets[seg_id, sh.number]}',
                                action='delete',
                                shotNumbers=(sh.number,),
                                segmentId=seg_id,
                                savedSec=saved_del,
                                reason=(
                                    f"Trailing silent beat {sh.number} ({saved_del:.1f}s) carries no dialogue or key turn."
                                    if is_en
                                    else f"末尾无台词空镜/停顿镜 {sh.number}（{saved_del:.1f}s）无新增剧情信息。"
                                ),
                                narrativeImpact=(
                                    'Cuts directly to next scene for tighter short-drama pacing without losing plot facts.'
                                    if is_en
                                    else '直接硬切进入下一场，收紧节奏且不损失任何主线剧情与对白。'
                                ),
                            ),
                        )
                    )

    for sc in scenes:
        for sh in (getattr(sc, 'shots', ()) or ()):
            spoken_ms = _spoken_floor_ms(sh)
            safe_target_ms = max(2500 if spoken_ms == 0 else 3500, spoken_ms)
            if sh.durationMs - safe_target_ms >= 1500:
                saved_t = round((sh.durationMs - safe_target_ms) / 1000.0, 1)
                candidates.append(
                    (
                        2,
                        -saved_t,
                        StoryboardTrimProposal(
                            id=f'trim-tighten-{targets[sh.segmentId, sh.number]}',
                            action='tighten',
                            shotNumbers=(sh.number,),
                            segmentId=getattr(sh, 'segmentId', None),
                            savedSec=saved_t,
                            targetDurationMs=safe_target_ms,
                            reason=(
                                f"Shot {sh.number} is set to {sh.durationMs / 1000:.1f}s while comfortable speech + action floor is {safe_target_ms / 1000:.1f}s."
                                if is_en
                                else f"镜头 {sh.number} 当前设定 {sh.durationMs / 1000:.1f}s，超出自然语速与动作缓冲下限（{safe_target_ms / 1000:.1f}s）。"
                            ),
                            narrativeImpact=(
                                f"Tightens dead air on {sh.number} to {safe_target_ms / 1000:.1f}s while keeping full spoken line readable."
                                if is_en
                                else f"仅收紧尾音多余留白至 {safe_target_ms / 1000:.1f}s，原句台词仍完整从容可读。"
                            ),
                        ),
                    )
                )

    known_trim_keys = tuple(a.key for a in (getattr(plan, 'assets', ()) or ()))
    for sc in scenes:
        sc_shots = list(getattr(sc, 'shots', ()) or ())
        for idx in range(len(sc_shots) - 1):
            sa, sb = sc_shots[idx], sc_shots[idx + 1]
            if sa.segmentId != sb.segmentId or (is_silent_reaction(sa) and is_silent_reaction(sb)):
                continue
            fl_a, fl_b = _spoken_floor_ms(sa), _spoken_floor_ms(sb)
            combined_floor = max(4000, fl_a + fl_b)
            cur_sum = sa.durationMs + sb.durationMs
            if fl_a and fl_b:
                a, b = sa.dialogueSpec, sb.dialogueSpec
                speaker_a = strip_at_prefix((a.speakerRef if a else None) or sa.speakerKey or (a.speakerLabel if a else None), known_trim_keys)
                speaker_b = strip_at_prefix((b.speakerRef if b else None) or sb.speakerKey or (b.speakerLabel if b else None), known_trim_keys)
                if not speaker_a or speaker_a != speaker_b:
                    continue
            if combined_floor <= min(max_clip_ms, 9000) and cur_sum - combined_floor >= 2000:
                saved_m = round((cur_sum - combined_floor) / 1000.0, 1)
                candidates.append(
                    (
                        3,
                        -saved_m,
                        StoryboardTrimProposal(
                            id=f'trim-merge-beat-{targets[sa.segmentId, sa.number]}',
                            action='merge',
                            shotNumbers=(sa.number, sb.number),
                            segmentId=sa.segmentId,
                            savedSec=saved_m,
                            targetDurationMs=combined_floor,
                            reason=(
                                f"Adjacent beats {sa.number} + {sb.number} ({cur_sum / 1000:.1f}s combined) occur in the same setup with {combined_floor / 1000:.1f}s speech floor."
                                if is_en
                                else f"同空间相邻镜头 {sa.number} 与 {sb.number}（合计 {cur_sum / 1000:.1f}s）可合并为 {combined_floor / 1000:.1f}s 连续节拍。"
                            ),
                            narrativeImpact=(
                                f"Combines {sa.number} and {sb.number} into one continuous shot while keeping both lines verbatim."
                                if is_en
                                else "合并为连续镜头，保留两镜完整对白并省去冗余切镜停顿。"
                            ),
                        ),
                    )
                )

    candidates.sort(key=lambda item: (item[0], item[1]))
    selected: list[StoryboardTrimProposal] = []
    for _, _, prop in candidates:
        scope = {(prop.segmentId, n) for n in prop.shotNumbers}
        if used_shots.intersection(scope) or not all(targets.get(key) for key in scope):
            continue
        selected.append(prop)
        used_shots.update(scope)
        if len(selected) >= 24:
            break
    return tuple(selected)


def verify_draft_artifact_readback(
    expected_plan: Any,
    persisted_plan: Any | None,
    snapshot: Any | None = None,
    *,
    expected_source_asset_ids: Sequence[Any] = (),
    locale: str = 'zh-CN',
) -> ArtifactReadbackReport:
    """Layer 1 readback check after saving a storyboard draft."""
    is_en = locale == 'en-US'
    discrepancies: list[ReadbackDiscrepancy] = []

    if persisted_plan is None:
        msg = (
            'Persisted storyboard draft could not be read back from storage.'
            if is_en
            else '持久化分镜草稿回读失败：未在存储中读到已保存的草稿记录。'
        )
        return ArtifactReadbackReport(
            stage='draft',
            passed=False,
            checkedCounts={'segments': 0, 'scenes': 0, 'shots': 0, 'assets': 0, 'durationMs': 0},
            discrepancies=(ReadbackDiscrepancy(code='draft_readback_missing', message=msg),),
            summary=msg,
        )

    plan_meta_fields = (
        'title',
        'overview',
        'episodeId',
        'idsFrozen',
        'style',
        'l1Constitution',
        'visualMotifPolarity',
        'expectedBeatSources',
        'expectedSpokenLines',
    )
    changed_plan_meta = [
        key for key in plan_meta_fields if getattr(expected_plan, key, None) != getattr(persisted_plan, key, None)
    ]
    if changed_plan_meta:
        discrepancies.append(
            ReadbackDiscrepancy(
                code='draft_plan_metadata_mismatch',
                expected=', '.join(changed_plan_meta),
                actual='changed',
                message=(
                    f"Persisted storyboard metadata ({', '.join(changed_plan_meta)}) differs from expected."
                    if is_en
                    else f"回读的分镜全局属性（{', '.join(changed_plan_meta)}）与保存前不一致。"
                ),
            )
        )

    exp_l3_list = tuple(getattr(expected_plan, 'l3Segments', ()) or ())
    per_l3_list = tuple(getattr(persisted_plan, 'l3Segments', ()) or ())
    exp_segs = [s.id for s in exp_l3_list]
    per_segs = [s.id for s in per_l3_list]
    if exp_segs != per_segs:
        discrepancies.append(
            ReadbackDiscrepancy(
                code='draft_segment_sequence_mismatch',
                expected=','.join(exp_segs),
                actual=','.join(per_segs),
                message=(
                    f"Persisted L3 segment sequence ({len(per_segs)}) differs from expected ({len(exp_segs)})."
                    if is_en
                    else f"回读的 L3 片段数量或顺序（{len(per_segs)} 段）与预期（{len(exp_segs)} 段）不一致。"
                ),
            )
        )
    elif exp_l3_list != per_l3_list:
        discrepancies.append(
            ReadbackDiscrepancy(
                code='draft_l3_segment_mismatch',
                expected='unchanged L3 segments',
                actual='changed',
                message=(
                    'Persisted L3 segment details differ from expected.'
                    if is_en
                    else '回读的 L3 片段字段与保存前不一致。'
                ),
            )
        )

    exp_assets_tuple = tuple(getattr(expected_plan, 'assets', ()) or ())
    per_assets_tuple = tuple(getattr(persisted_plan, 'assets', ()) or ())
    if exp_assets_tuple != per_assets_tuple:
        discrepancies.append(
            ReadbackDiscrepancy(
                code='draft_assets_mismatch',
                expected=','.join(a.key for a in exp_assets_tuple),
                actual=','.join(a.key for a in per_assets_tuple),
                message=(
                    'Persisted L2 asset manifest differs from expected.'
                    if is_en
                    else '回读的 L2 资产设定清单与保存前不一致。'
                ),
            )
        )

    exp_scenes = tuple(getattr(expected_plan, 'scenes', ()) or ())
    per_scenes = tuple(getattr(persisted_plan, 'scenes', ()) or ())
    exp_scene_headers = [(getattr(sc, 'sceneId', None), sc.title, len(sc.shots)) for sc in exp_scenes]
    per_scene_headers = [(getattr(sc, 'sceneId', None), sc.title, len(sc.shots)) for sc in per_scenes]
    if exp_scene_headers != per_scene_headers:
        discrepancies.append(
            ReadbackDiscrepancy(
                code='draft_scenes_mismatch',
                expected=str(len(exp_scene_headers)),
                actual=str(len(per_scene_headers)),
                message=(
                    'Persisted scene boundaries or titles differ from expected.'
                    if is_en
                    else '回读的场次边界、标题或每场分镜数量与保存前不一致。'
                ),
            )
        )

    exp_shots = [sh for sc in exp_scenes for sh in sc.shots]
    per_shots = [sh for sc in per_scenes for sh in sc.shots]
    exp_shot_nums = [sh.number for sh in exp_shots]
    per_shot_nums = [sh.number for sh in per_shots]
    if exp_shot_nums != per_shot_nums:
        discrepancies.append(
            ReadbackDiscrepancy(
                code='draft_shot_sequence_mismatch',
                expected=','.join(exp_shot_nums[:12]),
                actual=','.join(per_shot_nums[:12]),
                message=(
                    f"Persisted shot count/order ({len(per_shot_nums)}) differs from expected ({len(exp_shot_nums)})."
                    if is_en
                    else f"回读的分镜数量或顺序（{len(per_shot_nums)} 镜）与预期（{len(exp_shot_nums)} 镜）不一致。"
                ),
            )
        )

    running_ms = 0
    for sh in per_shots:
        expected_tc = format_mm_ss(running_ms)
        actual_tc = getattr(sh, 'startTimecode', None)
        if actual_tc and actual_tc != expected_tc:
            discrepancies.append(
                ReadbackDiscrepancy(
                    code='draft_timecode_mismatch',
                    targetId=sh.number,
                    expected=expected_tc,
                    actual=actual_tc,
                    message=(
                        f"Persisted shot {sh.number} startTimecode '{actual_tc}' does not match cumulative '{expected_tc}'."
                        if is_en
                        else f"回读镜头 {sh.number} 的起始时码「{actual_tc}」与累计时长「{expected_tc}」不一致。"
                    ),
                )
            )
        running_ms += int(sh.durationMs)

    exp_total_ms = sum(int(sh.durationMs) for sh in exp_shots)
    if running_ms != exp_total_ms:
        discrepancies.append(
            ReadbackDiscrepancy(
                code='draft_total_duration_mismatch',
                expected=str(exp_total_ms),
                actual=str(running_ms),
                message=(
                    f"Persisted total duration {running_ms}ms differs from expected {exp_total_ms}ms."
                    if is_en
                    else f"回读总时长 {running_ms}ms 与预期总时长 {exp_total_ms}ms 不一致。"
                ),
            )
        )

    per_assets = {a.key: a for a in (getattr(persisted_plan, 'assets', ()) or ())}
    per_asset_names = {a.name.strip().lower() for a in per_assets.values()}
    known_per_keys = tuple(per_assets.keys())

    for index, sh in enumerate(per_shots):
        if index < len(exp_shots):
            expected = exp_shots[index]
            fields = (
                'number',
                'shotKey',
                'sceneId',
                'segmentId',
                'durationMs',
                'text',
                'visualPrompt',
                'motionPrompt',
                'firstFrame',
                'actionAndLanding',
                'shotProse',
                'shotSizeAndAngle',
                'shotSize',
                'cameraAngle',
                'cameraMove',
                'lighting',
                'dialogue',
                'dialogueSpec',
                'speakerKey',
                'soundCue',
                'soundAndEdit',
                'continuityFromPrev',
                'overlayText',
                'overlayContinueFromPrev',
                'characterKeys',
                'sceneKey',
                'propKeys',
                'excludedPropKeys',
                'subjectRefs',
                'counterpartRefs',
                'environmentRef',
                'propStateRefs',
                'propTransitions',
                'dominantSubjectKey',
                'beatGroupId',
                'beatKind',
                'blockingPosition',
                'facingDirection',
                'clipSceneBlocking',
                'clipAudioDirection',
                'pinnedAssetRevisions',
                'foreshadowingTag',
                'tensionIntensity',
                'segmentArchetype',
                'cameraMovementKind',
                'sources',
            )
            changed = [key for key in fields if getattr(expected, key, None) != getattr(sh, key, None)]
            if changed:
                discrepancies.append(ReadbackDiscrepancy(
                    code='draft_shot_fields_mismatch', targetId=sh.number,
                    expected=', '.join(changed), actual='changed',
                    message=(f"Saved shot {sh.number} differs from the authored draft ({', '.join(changed)})."
                             if is_en else f"回读镜头 {sh.number} 的字段（{', '.join(changed)}）与保存前不一致。"),
                ))
        ff_val = (getattr(sh, 'firstFrame', None) or getattr(sh, 'visualPrompt', None) or '').strip()
        act_val = (getattr(sh, 'actionAndLanding', None) or getattr(sh, 'motionPrompt', None) or '').strip()
        if not ff_val or ff_val != static_opening_frame(ff_val, sh.shotProse) or (sh.shotProse and ff_val == act_val):
            discrepancies.append(
                ReadbackDiscrepancy(
                    code='draft_empty_first_frame',
                    targetId=sh.number,
                    expected='separate static opening',
                    actual=ff_val[:100] or 'empty',
                    message=(
                        f"Shot {sh.number} needs a separate static opening composition."
                        if is_en
                        else f"产物回读核验：镜头 {sh.number} 缺少独立的起始静帧。"
                    ),
                )
            )
        if not act_val:
            discrepancies.append(
                ReadbackDiscrepancy(
                    code='draft_empty_action_landing',
                    targetId=sh.number,
                    expected='non-empty actionAndLanding',
                    actual='empty',
                    message=(
                        f"Readback check: shot {sh.number} has an empty actionAndLanding."
                        if is_en
                        else f"产物回读核验：镜头 {sh.number} 的动作与落点（actionAndLanding）为空。"
                    ),
                )
            )

        ref_tokens: list[str] = []
        for sr in getattr(sh, 'subjectRefs', ()) or ():
            ref_tokens.append(sr.assetKey)
        for cr in getattr(sh, 'counterpartRefs', ()) or ():
            ref_tokens.append(cr)
        env_r = getattr(sh, 'environmentRef', None)
        if env_r is not None and env_r.assetKey:
            ref_tokens.append(env_r.assetKey)
        for pr in getattr(sh, 'propStateRefs', ()) or ():
            ref_tokens.append(pr.assetKey)
        ds_r = getattr(sh, 'dialogueSpec', None)
        if ds_r is not None and ds_r.speakerRef:
            ref_tokens.append(ds_r.speakerRef)
        for ck in getattr(sh, 'characterKeys', ()) or ():
            ref_tokens.append(ck)
        if getattr(sh, 'sceneKey', None):
            ref_tokens.append(str(sh.sceneKey))
        for pk in getattr(sh, 'propKeys', ()) or ():
            ref_tokens.append(pk)
        if sh.dominantSubjectKey:
            ref_tokens.append(sh.dominantSubjectKey)
        for move in sh.propTransitions:
            ref_tokens.append(move.assetKey)
            if move.holderRef:
                ref_tokens.append(move.holderRef)
        ref_tokens.extend(_prose_asset_tokens(sh, known_per_keys))

        seen_bad_toks: set[str] = set()
        for raw_tok in ref_tokens:
            clean_tok = strip_at_prefix(raw_tok, known_per_keys)
            if not clean_tok:
                continue
            if clean_tok.startswith('unregistered:'):
                uname = clean_tok.partition(':')[2].strip()
                if uname and uname.lower() not in per_asset_names and uname not in seen_bad_toks:
                    seen_bad_toks.add(uname)
                    discrepancies.append(
                        ReadbackDiscrepancy(
                            code='draft_unresolved_asset_ref',
                            targetId=sh.number,
                            expected='registered L2 asset',
                            actual=uname,
                            message=(
                                f"Readback check: shot {sh.number} references unregistered L2 asset '{uname}'."
                                if is_en
                                else f"产物回读核验：镜头 {sh.number} 引用了未在已保存 L2 设定池登记的资产「{uname}」。"
                            ),
                        )
                    )
            elif clean_tok not in per_assets and clean_tok.lower() not in per_asset_names and clean_tok not in seen_bad_toks:
                seen_bad_toks.add(clean_tok)
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='draft_unresolved_asset_ref',
                        targetId=sh.number,
                        expected='registered L2 @ID',
                        actual=f'@{clean_tok}',
                        message=(
                            f"Readback check: shot {sh.number} references @{clean_tok}, which does not exist in persisted L2 assets."
                            if is_en
                            else f"产物回读核验：镜头 {sh.number} 引用的 @{clean_tok} 不存在于已保存的 L2 资产清单中。"
                        ),
                    )
                )

    if snapshot is not None:
        persisted_asset_ids = {str(a.id) for a in (getattr(snapshot, 'assets', ()) or ())}
        for src_aid in expected_source_asset_ids:
            if str(src_aid) not in persisted_asset_ids:
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='draft_source_asset_missing',
                        targetId=str(src_aid),
                        expected=str(src_aid),
                        actual='missing',
                        message=(
                            f"Readback check: source script asset {src_aid} is missing from project storage."
                            if is_en
                            else f"产物回读核验：源剧本素材 {src_aid} 未在项目持久化仓储中找到。"
                        ),
                    )
                )

    passed = len(discrepancies) == 0
    counts = {
        'segments': len(per_segs),
        'scenes': len(getattr(persisted_plan, 'scenes', ()) or ()),
        'shots': len(per_shots),
        'assets': len(per_assets),
        'durationMs': running_ms,
    }
    summary = (
        (
            f"Layer 1 readback verified: {counts['segments']} segment(s), {counts['shots']} shot(s) ({format_mm_ss(running_ms)}), and {counts['assets']} L2 asset(s) match persisted storage."
            if is_en
            else f"第 1 层产物回读通过：已回读核对 {counts['segments']} 段、{counts['shots']} 镜（{format_mm_ss(running_ms)}）及 {counts['assets']} 项 L2 设定引用一致。"
        )
        if passed
        else (
            f"Layer 1 readback found {len(discrepancies)} discrepancy/incomplete item(s) across persisted draft."
            if is_en
            else f"第 1 层产物回读检出 {len(discrepancies)} 项未闭合字段或引用差异（已如实标记，未做静默伪造）。"
        )
    )
    return ArtifactReadbackReport(
        stage='draft',
        passed=passed,
        checkedCounts=counts,
        discrepancies=tuple(discrepancies),
        summary=summary,
    )


def verify_place_artifact_readback(
    persisted_snapshot: Any,
    *,
    expected_meta: dict[str, Any],
    mode: str,
    expected_item_ids: Sequence[str] = (),
    locale: str = 'zh-CN',
) -> ArtifactReadbackReport:
    """Layer 1 readback check after `place_storyboard` or `unpack_workflow_clip`."""
    _ = mode
    is_en = locale == 'en-US'
    discrepancies: list[ReadbackDiscrepancy] = []

    persisted_items = {str(it.id): it for it in (getattr(persisted_snapshot, 'canvasItems', ()) or ()) if getattr(it, 'visible', True)}
    persisted_docs = {str(d.id): d for d in (getattr(persisted_snapshot, 'editorDocuments', ()) or ())}
    persisted_assets = {str(a.id): a for a in (getattr(persisted_snapshot, 'assets', ()) or ())}
    persisted_specs = {str(s.id): s for s in (getattr(persisted_snapshot, 'generationSpecs', ()) or ())}
    persisted_refs = list(getattr(persisted_snapshot, 'references', ()) or ())
    active_refs_by_spec: dict[str, list[Any]] = {}
    for ref in persisted_refs:
        if getattr(ref, 'active', True):
            active_refs_by_spec.setdefault(str(getattr(ref, 'targetSpecId', '')), []).append(ref)

    for exp_id in expected_item_ids:
        if str(exp_id) not in persisted_items:
            discrepancies.append(
                ReadbackDiscrepancy(
                    code='place_canvas_node_missing',
                    targetId=str(exp_id),
                    expected='visible canvas item',
                    actual='missing',
                    message=(
                        f"Readback check: placed canvas node {exp_id} is missing from persisted ProjectSnapshot."
                        if is_en
                        else f"画布回读核验：预期落图的节点 {exp_id} 未在持久化项目快照中找到。"
                    ),
                )
            )

    asset_placements = list(expected_meta.get('assetPlacements') or expected_meta.get('assets') or ())
    shot_placements = list(expected_meta.get('shotPlacements') or expected_meta.get('shots') or ())
    raw_expected_contracts = expected_meta.get('expectedNodeContracts')
    expected_node_contracts: dict[str, dict[str, Any]] = (
        dict(raw_expected_contracts) if isinstance(raw_expected_contracts, dict) else {}
    )
    checked_contract_node_ids: set[str] = set()

    def _verify_node_contract(node_id_str: str, canvas_item: Any, label_str: str) -> None:
        exp_contract = expected_node_contracts.get(node_id_str)
        if not isinstance(exp_contract, dict):
            return
        checked_contract_node_ids.add(node_id_str)
        exp_kind_c = exp_contract.get('kind')
        actual_kind_c = getattr(canvas_item, 'kind', None)
        if exp_kind_c is not None and actual_kind_c != exp_kind_c:
            discrepancies.append(
                ReadbackDiscrepancy(
                    code='place_shot_node_corrupted',
                    targetId=node_id_str,
                    expected=f'kind={exp_kind_c}',
                    actual=f'kind={actual_kind_c}',
                    message=(
                        f"Readback check: node '{label_str}' ({node_id_str}) kind changed from '{exp_kind_c}' to '{actual_kind_c}'."
                        if is_en
                        else f"画布回读核验：节点「{label_str}」（{node_id_str}）类型与预期草稿不一致。"
                    ),
                )
            )
            return
        exp_title_c = exp_contract.get('title')
        actual_title_c = getattr(canvas_item, 'title', None)
        if exp_title_c is not None and actual_title_c != exp_title_c:
            discrepancies.append(
                ReadbackDiscrepancy(
                    code='place_shot_node_corrupted',
                    targetId=node_id_str,
                    expected=f'title={exp_title_c}',
                    actual=f'title={actual_title_c}',
                    message=(
                        f"Readback check: node '{label_str}' ({node_id_str}) title '{actual_title_c}' does not match expected '{exp_title_c}'."
                        if is_en
                        else f"画布回读核验：节点「{label_str}」（{node_id_str}）标题与预期草稿不一致。"
                    ),
                )
            )
            return
        if 'parentId' in exp_contract:
            exp_parent_c = exp_contract.get('parentId')
            actual_parent_c = (
                str(canvas_item.parentId) if getattr(canvas_item, 'parentId', None) is not None else None
            )
            if actual_parent_c != exp_parent_c:
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_shot_node_corrupted',
                        targetId=node_id_str,
                        expected=f'parentId={exp_parent_c}',
                        actual=f'parentId={actual_parent_c}',
                        message=(
                            f"Readback check: node '{label_str}' ({node_id_str}) parent group '{actual_parent_c}' does not match expected '{exp_parent_c}'."
                            if is_en
                            else f"画布回读核验：节点「{label_str}」（{node_id_str}）所属场次分组与预期草稿不一致。"
                        ),
                    )
                )
                return
        item_binding = getattr(canvas_item, 'binding', None)
        actual_role = getattr(item_binding, 'role', None)
        exp_role_c = exp_contract.get('bindingRole')
        if exp_role_c is not None and actual_role != exp_role_c:
            discrepancies.append(
                ReadbackDiscrepancy(
                    code='place_shot_node_corrupted',
                    targetId=node_id_str,
                    expected=f'bindingRole={exp_role_c}',
                    actual=f'bindingRole={actual_role}',
                    message=(
                        f"Readback check: node '{label_str}' ({node_id_str}) binding role changed from '{exp_role_c}' to '{actual_role}'."
                        if is_en
                        else f"画布回读核验：节点「{label_str}」（{node_id_str}）绑定角色与预期不一致。"
                    ),
                )
            )
            return
        if actual_role == 'empty' and 'manualText' in exp_contract:
            actual_text = getattr(item_binding, 'manualText', None)
            if actual_text != exp_contract.get('manualText'):
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_shot_node_corrupted',
                        targetId=node_id_str,
                        expected=str(exp_contract.get('manualText') or '')[:120],
                        actual=str(actual_text or '')[:120],
                        message=(
                            f"Readback check: text card '{label_str}' ({node_id_str}) text does not match prepared placement."
                            if is_en
                            else f"画布回读核验：文本节点「{label_str}」（{node_id_str}）内容与预期落图草稿不一致。"
                        ),
                    )
                )
        elif actual_role == 'editor' and exp_contract.get('editorId'):
            actual_editor_id = str(getattr(getattr(item_binding, 'objectRef', None), 'id', ''))
            if actual_editor_id != exp_contract['editorId']:
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_anchor_node_corrupted',
                        targetId=node_id_str,
                        expected=str(exp_contract['editorId']),
                        actual=actual_editor_id,
                        message=(
                            f"Readback check: subject node '{label_str}' ({node_id_str}) points to unexpected editor {actual_editor_id}."
                            if is_en
                            else f"画布回读核验：主体节点「{label_str}」（{node_id_str}）绑定的设定文档与预期不一致。"
                        ),
                    )
                )
        elif actual_role == 'material' and exp_contract.get('assetId'):
            actual_asset_id = str(getattr(getattr(item_binding, 'objectRef', None), 'assetId', ''))
            if actual_asset_id != exp_contract['assetId']:
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_anchor_node_corrupted',
                        targetId=node_id_str,
                        expected=str(exp_contract['assetId']),
                        actual=actual_asset_id,
                        message=(
                            f"Readback check: material node '{label_str}' ({node_id_str}) points to unexpected asset {actual_asset_id}."
                            if is_en
                            else f"画布回读核验：素材节点「{label_str}」（{node_id_str}）绑定的资产与预期不一致。"
                        ),
                    )
                )
        elif actual_role == 'generation' and exp_contract.get('specId'):
            bound_spec_id = str(getattr(getattr(item_binding, 'objectRef', None), 'id', ''))
            exp_spec_id = str(exp_contract['specId'])
            if bound_spec_id != exp_spec_id:
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_shot_node_corrupted',
                        targetId=node_id_str,
                        expected=f'specId={exp_spec_id}',
                        actual=f'specId={bound_spec_id}',
                        message=(
                            f"Readback check: node '{label_str}' ({node_id_str}) is bound to generation spec {bound_spec_id}, expected {exp_spec_id}."
                            if is_en
                            else f"画布回读核验：节点「{label_str}」（{node_id_str}）绑定的生成配置为 {bound_spec_id}，与预期 {exp_spec_id} 不一致。"
                        ),
                    )
                )
                return
            bound_spec = persisted_specs.get(bound_spec_id)
            if bound_spec is None:
                return
            actual_model_id = (
                str(bound_spec.modelConfigId) if getattr(bound_spec, 'modelConfigId', None) is not None else None
            )
            actual_params = (
                bound_spec.parameters.model_dump(mode='json')
                if hasattr(getattr(bound_spec, 'parameters', None), 'model_dump')
                else None
            )
            if (
                getattr(bound_spec, 'kind', None) != exp_contract.get('specKind')
                or actual_model_id != exp_contract.get('modelConfigId')
                or getattr(bound_spec, 'prompt', None) != exp_contract.get('prompt')
                or ('parameters' in exp_contract and actual_params != exp_contract.get('parameters'))
            ):
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_shot_node_corrupted',
                        targetId=node_id_str,
                        expected=f"{exp_contract.get('specKind')}:{str(exp_contract.get('prompt') or '')[:120]}",
                        actual=f"{getattr(bound_spec, 'kind', None)}:{str(getattr(bound_spec, 'prompt', None) or '')[:120]}",
                        message=(
                            f"Readback check: generation spec {bound_spec_id} for '{label_str}' ({node_id_str}) does not match prepared prompt or parameters."
                            if is_en
                            else f"画布回读核验：节点「{label_str}」（{node_id_str}）关联生成配置 {bound_spec_id} 的提示词或参数与预期草稿不一致。"
                        ),
                    )
                )
    checked_anchors = 0
    anchor_ref_id_by_key: dict[str, str] = {}
    for ap in asset_placements:
        ap_key = str(ap.get('key') or '').strip()
        ref_id = str(ap.get('referenceItemId') or ap.get('anchorImageItemId') or ap.get('subjectItemId') or '')
        if ap_key and ref_id:
            anchor_ref_id_by_key[ap_key] = ref_id
        if not ref_id:
            continue
        checked_anchors += 1
        for slot_field, expected_slot_kind in (('subjectItemId', 'subject'), ('anchorImageItemId', 'image')):
            slot_id = str(ap.get(slot_field) or '')
            if not slot_id:
                continue
            slot_item = persisted_items.get(slot_id)
            if slot_item is None:
                if slot_id != ref_id:
                    discrepancies.append(
                        ReadbackDiscrepancy(
                            code='place_anchor_node_missing',
                            targetId=slot_id,
                            expected=f"{expected_slot_kind}:{ap.get('name') or ap_key}",
                            actual='missing',
                            message=(
                                f"Readback check: anchor sibling '{ap.get('name')}' ({slot_id}) is missing on canvas."
                                if is_en
                                else f"画布回读核验：定妆关联节点「{ap.get('name')}」（{slot_id}）未在持久化画布中找到。"
                            ),
                        )
                    )
            elif getattr(slot_item, 'kind', None) != expected_slot_kind:
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_anchor_node_corrupted',
                        targetId=slot_id,
                        expected=expected_slot_kind,
                        actual=str(getattr(slot_item, 'kind', None)),
                        message=(
                            f"Readback check: anchor node '{ap.get('name')}' ({slot_id}) changed kind."
                            if is_en
                            else f"画布回读核验：定妆节点「{ap.get('name')}」（{slot_id}）节点类型异常。"
                        ),
                    )
                )
        anchor_item = persisted_items.get(ref_id)
        if anchor_item is None:
            discrepancies.append(
                ReadbackDiscrepancy(
                    code='place_anchor_node_missing',
                    targetId=ref_id,
                    expected=str(ap.get('name') or ap.get('key')),
                    actual='missing',
                    message=(
                        f"Readback check: core anchor node '{ap.get('name')}' ({ref_id}) is missing on canvas."
                        if is_en
                        else f"画布回读核验：核心定妆节点「{ap.get('name')}」（{ref_id}）未在持久化画布中找到。"
                    ),
                )
            )
            continue
        for tag in getattr(anchor_item, 'tags', ()) or ():
            if tag.startswith('drama-subject-doc:'):
                sdoc_id = tag.partition(':')[2]
                if sdoc_id and sdoc_id not in persisted_docs:
                    discrepancies.append(
                        ReadbackDiscrepancy(
                            code='place_subject_doc_missing',
                            targetId=sdoc_id,
                            expected='SubjectDocument',
                            actual='missing',
                            message=(
                                f"Readback check: SubjectDocument {sdoc_id} for '{ap.get('name')}' is missing."
                                if is_en
                                else f"画布回读核验：角色「{ap.get('name')}」关联的主体设定文档 {sdoc_id} 缺失。"
                            ),
                        )
                    )

    def _ref_source_canvas_id(ref_obj: Any) -> str:
        binding_kind = getattr(ref_obj, 'binding', '')
        if binding_kind == 'follow_current':
            return str(getattr(getattr(ref_obj, 'source', None), 'id', '') or '')
        if binding_kind == 'pinned':
            sv = getattr(ref_obj, 'sourceVersion', None)
            return str(getattr(sv, 'id', '') or '') if sv is not None else ''
        return ''

    persisted_shot_orders: list[int] = []
    placed_shot_spec_ids: set[str] = set()
    checked_group_ids: set[str] = set()
    checked_anchor_edge_pairs: set[tuple[str, str]] = set()
    for sp in shot_placements:
        group_id_str = str(sp.get('sceneGroupId') or '')
        if group_id_str and group_id_str not in checked_group_ids:
            checked_group_ids.add(group_id_str)
            grp_item = persisted_items.get(group_id_str)
            if grp_item is None or getattr(grp_item, 'kind', None) != 'group':
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_scene_group_missing',
                        targetId=group_id_str,
                        expected='group',
                        actual='missing' if grp_item is None else str(getattr(grp_item, 'kind', None)),
                        message=(
                            f"Readback check: scene group {group_id_str} is missing or not a group item."
                            if is_en
                            else f"画布回读核验：场次分组节点 {group_id_str} 缺失或类型异常。"
                        ),
                    )
                )

        primary_id = str(sp.get('imageItemId') or sp.get('videoItemId') or sp.get('textItemId') or '')
        slot_spec_id: dict[str, str] = {}
        for field_name, exp_kind, exp_role in (
            ('textItemId', 'text', 'empty'),
            ('imageItemId', 'image', 'generation'),
            ('videoItemId', 'video', 'generation'),
            ('audioItemId', 'audio', 'generation'),
        ):
            node_id = str(sp.get(field_name) or '')
            if not node_id:
                continue
            s_item = persisted_items.get(node_id)
            if s_item is None:
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_shot_node_missing',
                        targetId=node_id,
                        expected=f"{exp_kind}:{sp.get('shotNumber') or node_id}",
                        actual='missing',
                        message=(
                            f"Readback check: shot {exp_kind} node '{sp.get('shotNumber')}' ({node_id}) is missing on canvas."
                            if is_en
                            else f"画布回读核验：分镜{exp_kind}节点「{sp.get('shotNumber')}」（{node_id}）未在持久化画布中找到。"
                        ),
                    )
                )
                continue
            actual_parent = str(getattr(s_item, 'parentId', '') or '')
            binding = getattr(s_item, 'binding', None)
            actual_role = getattr(binding, 'role', None)
            if (
                getattr(s_item, 'kind', None) != exp_kind
                or (group_id_str and actual_parent != group_id_str)
                or actual_role != exp_role
            ):
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_shot_node_corrupted',
                        targetId=node_id,
                        expected=f'{exp_kind}/{exp_role}@{group_id_str}',
                        actual=f"{getattr(s_item, 'kind', None)}/{actual_role}@{actual_parent}",
                        message=(
                            f"Readback check: shot node '{sp.get('shotNumber')}' ({node_id}) lost its expected kind, binding, or scene group."
                            if is_en
                            else f"画布回读核验：分镜节点「{sp.get('shotNumber')}」（{node_id}）的类型、绑定或所属分组与预期不一致。"
                        ),
                    )
                )
                continue
            if exp_kind == 'text':
                if not (getattr(binding, 'manualText', None) or '').strip():
                    discrepancies.append(
                        ReadbackDiscrepancy(
                            code='place_shot_node_corrupted',
                            targetId=node_id,
                            expected='non-empty manualText',
                            actual='empty',
                            message=(
                                f"Readback check: shot text card '{sp.get('shotNumber')}' ({node_id}) has empty text."
                                if is_en
                                else f"画布回读核验：分镜文本卡「{sp.get('shotNumber')}」（{node_id}）内容为空。"
                            ),
                        )
                    )
                else:
                    _verify_node_contract(node_id, s_item, str(sp.get('shotNumber') or node_id))
            elif exp_role == 'generation':
                spec_id_str = str(binding.objectRef.id)
                placed_shot_spec_ids.add(spec_id_str)
                slot_spec_id[field_name] = spec_id_str
                spec_obj = persisted_specs.get(spec_id_str)
                if spec_obj is None or not (getattr(spec_obj, 'prompt', None) or '').strip():
                    discrepancies.append(
                        ReadbackDiscrepancy(
                            code='place_shot_node_corrupted',
                            targetId=node_id,
                            expected='non-empty GenerationSpec prompt',
                            actual='missing' if spec_obj is None else 'empty prompt',
                            message=(
                                f"Readback check: generation spec {spec_id_str} for shot '{sp.get('shotNumber')}' is missing or empty."
                                if is_en
                                else f"画布回读核验：分镜「{sp.get('shotNumber')}」关联的生成配置 {spec_id_str} 缺失或提示词为空。"
                            ),
                        )
                    )
                else:
                    _verify_node_contract(node_id, s_item, str(sp.get('shotNumber') or node_id))

            if node_id == primary_id:
                for tag in getattr(s_item, 'tags', ()) or ():
                    if tag.startswith('drama-order:'):
                        ord_str = tag.partition(':')[2]
                        if ord_str.isdigit():
                            persisted_shot_orders.append(int(ord_str))

        retained_keys = list(sp.get('retainedReferenceKeys') or ())
        anchor_target_spec_id = slot_spec_id.get('imageItemId') or slot_spec_id.get('videoItemId')
        if anchor_target_spec_id and retained_keys:
            actual_sources = {
                _ref_source_canvas_id(r)
                for r in active_refs_by_spec.get(anchor_target_spec_id, ())
            }
            for rk in retained_keys:
                exp_src_id = anchor_ref_id_by_key.get(str(rk), '')
                if not exp_src_id:
                    continue
                pair = (anchor_target_spec_id, exp_src_id)
                if pair in checked_anchor_edge_pairs:
                    continue
                checked_anchor_edge_pairs.add(pair)
                if exp_src_id not in actual_sources:
                    discrepancies.append(
                        ReadbackDiscrepancy(
                            code='place_reference_edge_missing',
                            targetId=anchor_target_spec_id,
                            expected=f'{rk}:{exp_src_id}',
                            actual='missing',
                            message=(
                                f"Readback check: reference edge from anchor '{rk}' ({exp_src_id}) to spec {anchor_target_spec_id} is missing."
                                if is_en
                                else f"画布回读核验：从定妆节点「{rk}」（{exp_src_id}）连向分镜配置 {anchor_target_spec_id} 的引用边缺失。"
                            ),
                        )
                    )

        img_node_id = str(sp.get('imageItemId') or '')
        vid_spec_id = slot_spec_id.get('videoItemId')
        if img_node_id and vid_spec_id:
            pair = (vid_spec_id, img_node_id)
            if pair not in checked_anchor_edge_pairs:
                checked_anchor_edge_pairs.add(pair)
                vid_sources = {
                    _ref_source_canvas_id(r)
                    for r in active_refs_by_spec.get(vid_spec_id, ())
                }
                if img_node_id not in vid_sources:
                    discrepancies.append(
                        ReadbackDiscrepancy(
                            code='place_reference_edge_missing',
                            targetId=vid_spec_id,
                            expected=img_node_id,
                            actual='missing',
                            message=(
                                f"Readback check: first-frame reference edge from image {img_node_id} to video spec {vid_spec_id} is missing."
                                if is_en
                                else f"画布回读核验：从首帧图节点 {img_node_id} 连向视频配置 {vid_spec_id} 的引用边缺失。"
                            ),
                        )
                    )

    for contract_node_id in expected_node_contracts:
        if contract_node_id in checked_contract_node_ids:
            continue
        persisted_contract_item = persisted_items.get(contract_node_id)
        if persisted_contract_item is not None:
            _verify_node_contract(
                contract_node_id,
                persisted_contract_item,
                str(getattr(persisted_contract_item, 'title', None) or contract_node_id),
            )

    if persisted_shot_orders != sorted(persisted_shot_orders):
        discrepancies.append(
            ReadbackDiscrepancy(
                code='place_shot_order_corrupted',
                expected=str(sorted(persisted_shot_orders)),
                actual=str(persisted_shot_orders),
                message=(
                    'Readback check: persisted shot drama-order tags are out of chronological sequence.'
                    if is_en
                    else '画布回读核验：持久化分镜节点的顺序标签（drama-order）与分镜时序不一致。'
                ),
            )
        )

    checked_edges = 0
    for ref in persisted_refs:
        if not getattr(ref, 'active', True):
            continue
        if str(getattr(ref, 'targetSpecId', '')) not in placed_shot_spec_ids:
            continue
        checked_edges += 1
        src = getattr(ref, 'source', None)
        if getattr(ref, 'binding', '') == 'follow_current':
            src_item_id = str(getattr(src, 'id', ''))
            if src_item_id not in persisted_items:
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_dangling_reference_edge',
                        targetId=str(ref.id),
                        expected=src_item_id,
                        actual='missing target anchor node',
                        message=(
                            f"Readback check: shot reference edge {ref.id} points to missing canvas anchor {src_item_id}."
                            if is_en
                            else f"画布回读核验：分镜引用连线 {ref.id} 指向的定妆节点 {src_item_id} 在画布上不存在。"
                        ),
                    )
                )
        elif getattr(ref, 'binding', '') == 'pinned':
            src_aid = str(getattr(src, 'assetId', ''))
            if src_aid and src_aid not in persisted_assets:
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_dangling_pinned_asset',
                        targetId=str(ref.id),
                        expected=src_aid,
                        actual='missing asset',
                        message=(
                            f"Readback check: pinned reference {ref.id} points to missing asset {src_aid}."
                            if is_en
                            else f"画布回读核验：锁定引用 {ref.id} 指向的资产 {src_aid} 在项目仓储中不存在。"
                        ),
                    )
                )
            sv = getattr(ref, 'sourceVersion', None)
            if sv is not None and str(getattr(sv, 'id', '')) not in persisted_items:
                discrepancies.append(
                    ReadbackDiscrepancy(
                        code='place_dangling_reference_edge',
                        targetId=str(ref.id),
                        expected=str(getattr(sv, 'id', '')),
                        actual='missing sourceVersion canvas item',
                        message=(
                            f"Readback check: pinned reference {ref.id} sourceVersion points to missing canvas item {getattr(sv, 'id', '')}."
                            if is_en
                            else f"画布回读核验：锁定引用 {ref.id} 的源画布节点 {getattr(sv, 'id', '')} 不存在。"
                        ),
                    )
                )

    passed = len(discrepancies) == 0
    counts = {
        'placedNodes': len(expected_item_ids) if expected_item_ids else (checked_anchors + len(shot_placements)),
        'coreAnchors': checked_anchors,
        'shotNodes': len(shot_placements),
        'referenceEdges': checked_edges,
    }
    summary = (
        (
            f"Layer 1 canvas readback verified: {counts['placedNodes']} node(s), {counts['coreAnchors']} core anchor(s), {counts['shotNodes']} clip/shot node(s), and {counts['referenceEdges']} reference edge(s) persisted intact."
            if is_en
            else f"第 1 层画布回读通过：已从仓储回读核对 {counts['placedNodes']} 个画布节点、{counts['coreAnchors']} 个核心定妆、{counts['shotNodes']} 个片段节点与 {counts['referenceEdges']} 条引用边。"
        )
        if passed
        else (
            f"Layer 1 canvas readback detected {len(discrepancies)} persistence discrepancy(ies)."
            if is_en
            else f"第 1 层画布回读检出 {len(discrepancies)} 项节点或引用边持久化差异。"
        )
    )
    return ArtifactReadbackReport(
        stage='place',
        passed=passed,
        checkedCounts=counts,
        discrepancies=tuple(discrepancies),
        summary=summary,
    )
