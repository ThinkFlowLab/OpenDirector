"""Stage 2 · Pure Model-Agnostic Directorial Shot Script.

Fine-grained beat-cut shot contracts (typical 2–5s), structured `DialogueTurn`
with zero `"Speaker:"` prefixes inside spoken text, explicit spatial blocking
(`inFrame` vs `offFrame`), structured `screenText` / `overlayText` supers, and
natural speaking-rate timing helpers.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from itertools import groupby
import math
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, model_validator

from ..projects import ProjectError
from .base import Contract, Identifier, PositiveInt, unique
from .contract_messages import contract_text
from .drama_continuity import PropTransition
from .drama_registry import (
    DramaAssetSpec,
    DramaStyleSpec,
    L1Constitution,
    ShotAssetStateRef,
    StoryboardBreakdownEngine,
    build_l1_constitution,
    clean_and_expand_prose,
    compute_compile_clip_duration_ms,
    ensure_at_prefix,
    format_mm_ss,
    infer_drama_locale,
    is_collective_ensemble_label,
    next_patch_shot_id,
    resolve_at_entity_tokens,
    scan_at_entity_keys,
    strip_at_prefix,
)

L3FunctionKind = Literal[
    '钩子',
    '铺垫',
    '冲突',
    '升级',
    '反转',
    '收尾钩',
    'hook',
    'setup',
    'conflict',
    'escalation',
    'reversal',
    'cliffhanger',
]

DialogueDeliveryMode = Literal['on_screen', 'off_screen', 'voiceover']
SegmentArchetype = Literal['establish', 'clash', 'climax', 'suspense']
ForeshadowingRole = Literal['plant', 'payoff']
CameraMovementKind = Literal['static', 'single', 'compound']

SINGLE_SHOT_MAX_MS = 6000

L3_FORBIDDEN_CAMERA_TERMS: tuple[str, ...] = (
    '大特写',
    '特写',
    '近景',
    '中近景',
    '中景',
    '中全景',
    '全景',
    '大远景',
    '远景',
    '推镜头',
    '拉镜头',
    '摇镜头',
    '移镜头',
    '移焦',
    '跟拍',
    '切镜',
    '慢动作',
    '越肩',
    '俯拍',
    '仰拍',
    '主观镜头',
    '空镜',
    'j-cut',
    'l-cut',
    'close-up',
    'wide shot',
    'medium shot',
    'push-in',
    'pull-back',
    'camera pan',
    'whip pan',
    'slow motion',
)

_HANZI_RE = re.compile(r'[\u4e00-\u9fff]')
_EN_WORD_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")
_CJK_OR_DIGIT_RE = re.compile(r'[\u4e00-\u9fff\u3400-\u4dbf\u3040-\u309f\u30a0-\u30ff0-9\uff10-\uff19]')
_LATIN_WORD_RE = re.compile(
    r"[A-Za-z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u00FF]+(?:['’][A-Za-z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u00FF]+)*"
)
_DIALOGUE_TAG_RE = re.compile(r'^(?:对白|台词|旁白|独白|Dialogue|Line|Speech)\s*[:：]\s*(.+)$', re.IGNORECASE)
_META_PREFIX_RE = re.compile(
    r'^(?:镜号|景别|机位|运镜|画面|动作|环境|场景|道具|音效|声音|配乐|音乐|备注|时长|出处|'
    r'大特写|特写|近景|中近景|中景|中远景|全景|远景|大远景|空镜|主观镜头|主观视角|俯拍|仰拍|平视|推镜|拉镜|摇镜|移镜|跟拍|'
    r'Shot|Camera|Visual|Picture|Action|Scene|Location|Prop|Props|Sound|SFX|BGM|Audio|Note|Duration|Source|'
    r'Close-up|Close up|Extreme close-up|Medium shot|Wide shot|Establishing shot|CU|ECU|MCU|MS|MLS|WS|EWS|POV)\s*[:：]',
    re.IGNORECASE,
)
_SPEAKER_LINE_RE = re.compile(r'^([^:：（()）【\[<>#*\x60]{1,32}?)(?:\s*[（(][^()（）]{1,40}[）)])?\s*[:：]\s*(.+)$')
_RAW_DIALOGUE_CELL_RE = re.compile(
    r'^(?P<speaker>[^:：\n（()）]{1,28}?)\s*(?:[（(](?P<mod>[^()（）\n]{1,60})[）)])?\s*(?:[:：]|\n)\s*(?P<body>[\s\S]+)$'
)
_INLINE_PAREN_RE = re.compile(r'[（(][^()（）]{1,40}[）)]')


class L3Segment(Contract):
    """Zero-camera narrative & emotional beat unit between Stage 1 assets and Stage 2 shots."""

    id: Identifier = Field(description='Frozen segment ID such as 1-1-seg1 or patch 1-1-seg1a.')
    sceneId: Identifier = Field(description='Parent scene ID such as 1-1.')
    sceneTitle: str = Field(min_length=1, max_length=160, description='Parent scene heading.')
    function: L3FunctionKind = Field(default='铺垫', description='Dramatic function of this narrative segment.')
    event: str = Field(
        min_length=1, max_length=400, description='One-sentence SVO plot event without camera terms.'
    )
    emotionCurve: str = Field(
        default='平稳→推进', max_length=160, description='Start -> End emotional trajectory.'
    )
    budgetSec: float = Field(default=12.0, gt=0, le=600, description='Allocated duration budget in seconds.')
    sourceLocators: tuple[str, ...] = Field(
        default=(), description='Anchored source document locators covered by this segment.'
    )
    shotIds: tuple[str, ...] = Field(
        default=(), description='Ordered L4 shot numbers belonging to this segment.'
    )
    segmentArchetype: SegmentArchetype | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Director-only dramatic archetype: establish, clash, climax, or suspense.',
    )


class ForeshadowingTag(Contract):
    """Director-only foreshadowing plant/payoff ledger tag (NEVER compiled into media prompts)."""

    role: ForeshadowingRole = Field(description='plant (natural action embed) or payoff (dramatic callback).')
    pairId: str = Field(min_length=1, max_length=80, description='Shared identifier linking plant -> payoff.')
    assetKey: str | None = Field(
        default=None,
        max_length=120,
        exclude_if=lambda value: value is None,
        description='Optional canonical @prop_id associated with this plant/payoff.',
    )


class ShotDialogueSpec(Contract):
    """Structured dialogue specification for a fine-grained directorial shot."""

    speakerRef: str | None = Field(
        default=None,
        max_length=120,
        exclude_if=lambda value: value is None,
        description='@char_id reference (or @unregistered:<name> when missing from L2).',
    )
    speakerLabel: str | None = Field(
        default=None,
        max_length=80,
        exclude_if=lambda value: value is None,
        description='Display speaker name from script/table.',
    )
    emotionTone: str | None = Field(
        default=None,
        max_length=120,
        exclude_if=lambda value: value is None,
        description='Parenthetical delivery emotion/action cue.',
    )
    deliveryMode: DialogueDeliveryMode = Field(
        default='on_screen', description='Spoken delivery mode: on_screen, off_screen, or voiceover.'
    )
    isContinuation: bool = Field(
        default=False, description='True when marked with (续) continuation.'
    )
    line: str = Field(
        default='', max_length=4000, description='Pure spoken words stripped of speaker & parentheticals.'
    )
    rawCell: str | None = Field(
        default=None,
        max_length=5000,
        exclude_if=lambda value: value is None,
        description='Original raw cell text for lossless round-tripping.',
    )


class DialogueTurn(Contract):
    """Normalized spoken dialogue turn guaranteed free of leading `'Speaker:'` prefixes inside `text`."""

    speakerKey: str | None = Field(default=None, description='Canonical character key when resolved.')
    speakerName: str = Field(description='Human-readable speaker display name.')
    emotionTone: str | None = Field(default=None, description='Delivery tone / vocal emphasis.')
    deliveryMode: DialogueDeliveryMode = Field(default='on_screen', description='on_screen, off_screen, or voiceover.')
    offScreen: bool = Field(default=False, description='True when voice is off_screen or voiceover.')
    isContinuation: bool = Field(default=False, description='True when continuing an earlier utterance.')
    text: str = Field(description='Pure spoken utterance stripped of speaker labels and quotes.')


class Citation(Contract):
    assetId: UUID = Field(description='Registered source document.')
    locator: Identifier = Field(description='Paragraph, sheet cell or line range.')
    excerpt: str | None = Field(
        default=None,
        max_length=2000,
        exclude_if=lambda value: value is None,
        description='Optional source excerpt preview.',
    )


class Shot(Contract):
    number: Identifier = Field(description='Original label, including leading zeros and repeats.')
    durationMs: int = Field(strict=True, gt=0, le=2**31 - 1, description='Estimated duration in milliseconds.')
    text: str = Field(pattern=r'\S', description="Picture, dialogue and sound in the user's language.")
    sources: tuple[Citation, ...] = Field(min_length=1, description='Ordered supporting passages.')
    shotKey: Identifier | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Stable shot key for placement and readback.',
    )
    characterKeys: tuple[Identifier, ...] = Field(
        default=(),
        exclude_if=lambda value: not value,
        description='Ordered character asset keys appearing in this shot.',
    )
    sceneKey: Identifier | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Optional scene asset key for this shot.',
    )
    propKeys: tuple[Identifier, ...] = Field(
        default=(),
        exclude_if=lambda value: not value,
        description='Ordered prop asset keys appearing in this shot.',
    )
    excludedPropKeys: tuple[Identifier, ...] = Field(
        default=(), exclude_if=lambda value: not value,
        description='Explicitly detached props. A prose mention cannot reattach them.',
    )
    visualPrompt: str | None = Field(
        default=None,
        max_length=20000,
        exclude_if=lambda value: value is None,
        description='Optional first-frame visual prompt without spoken subtitle text.',
    )
    motionPrompt: str | None = Field(
        default=None,
        max_length=20000,
        exclude_if=lambda value: value is None,
        description='Optional camera and character motion prompt for video generation.',
    )
    speakerKey: Identifier | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Optional speaking character asset key.',
    )
    dialogue: str | None = Field(
        default=None,
        max_length=10000,
        exclude_if=lambda value: value is None,
        description='Spoken dialogue for timing checks and speech drafts.',
    )
    soundCue: str | None = Field(
        default=None,
        max_length=4000,
        exclude_if=lambda value: value is None,
        description='Optional sound effect or ambience cue.',
    )
    sceneId: str | None = Field(
        default=None,
        max_length=64,
        exclude_if=lambda value: value is None,
        description='Parent scene ID such as 1-1.',
    )
    segmentId: str | None = Field(
        default=None,
        max_length=80,
        exclude_if=lambda value: value is None,
        description='Parent L3 segment ID such as 1-1-seg1.',
    )
    startTimecode: str | None = Field(
        default=None,
        max_length=16,
        exclude_if=lambda value: value is None,
        description='Derived cascading MM:SS start timecode.',
    )
    compileClipDurationMs: int | None = Field(
        default=None,
        ge=1000,
        le=60000,
        exclude_if=lambda value: value is None,
        description='Model clip duration in milliseconds clamped to video model bounds.',
    )
    shotSizeAndAngle: str | None = Field(
        default=None,
        max_length=200,
        exclude_if=lambda value: value is None,
        description='Column 4: Framing scale and camera angle.',
    )
    shotSize: str | None = Field(
        default=None,
        max_length=80,
        exclude_if=lambda value: value is None,
        description='Normalized shot scale prefix.',
    )
    cameraAngle: str | None = Field(
        default=None,
        max_length=160,
        exclude_if=lambda value: value is None,
        description='Camera elevation and perspective angle.',
    )
    cameraMove: str | None = Field(
        default=None,
        max_length=300,
        exclude_if=lambda value: value is None,
        description='Column 5: Fixed or start -> target camera trajectory.',
    )
    subjectRefs: tuple[ShotAssetStateRef, ...] = Field(
        default=(),
        exclude_if=lambda value: not value,
        description='Primary in-frame @char_id references with active stateKey.',
    )
    counterpartRefs: tuple[str, ...] = Field(
        default=(),
        exclude_if=lambda value: not value,
        description='Counterpart in-frame @char_id references.',
    )
    environmentRef: ShotAssetStateRef | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='@scene_id reference with active timeStateKey.',
    )
    propStateRefs: tuple[ShotAssetStateRef, ...] = Field(
        default=(),
        exclude_if=lambda value: not value,
        description='Key @prop_id references with active stateVariant key.',
    )
    lighting: str | None = Field(
        default=None,
        max_length=500,
        exclude_if=lambda value: value is None,
        description='Per-shot lighting setup.',
    )
    firstFrame: str | None = Field(
        default=None,
        max_length=10000,
        exclude_if=lambda value: value is None,
        description='Column 6: Pure t=0 static frame composition.',
    )
    actionAndLanding: str | None = Field(
        default=None,
        max_length=10000,
        exclude_if=lambda value: value is None,
        description='Column 7: Single core action verb and cut landing point.',
    )
    dialogueSpec: ShotDialogueSpec | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Column 8: Structured speaker, deliveryMode, continuation & pure line.',
    )
    soundAndEdit: str | None = Field(
        default=None,
        max_length=4000,
        exclude_if=lambda value: value is None,
        description='Column 9: SFX cue and physical cut / J-cut / L-cut bridge.',
    )
    continuityFromPrev: str | None = Field(
        default=None,
        max_length=1000,
        exclude_if=lambda value: value is None,
        description='180-degree axis, eyeline, or prop handoff from previous shot.',
    )
    overlayText: str | None = Field(
        default=None,
        max_length=1000,
        exclude_if=lambda value: value is None,
        description='Column 10: Resolved on-screen super/caption text (`screenText` alias supported).',
    )
    overlayContinueFromPrev: bool = Field(
        default=False,
        exclude_if=lambda value: not value,
        description='True when Column 10 continues the previous shot screen caption.',
    )
    pinnedAssetRevisions: dict[str, int] = Field(
        default_factory=dict,
        exclude_if=lambda value: not value,
        description='Pinned @ID@vN asset revisions for blast-radius tracking.',
    )
    tensionIntensity: int | None = Field(
        default=None,
        ge=1,
        le=10,
        exclude_if=lambda value: value is None,
        description='Director-only 1..10 dramatic tension intensity driving curve audit & dynamic clip packing.',
    )
    segmentArchetype: SegmentArchetype | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Director-only beat archetype: establish, clash, climax, or suspense.',
    )
    foreshadowingTag: ForeshadowingTag | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Director-only foreshadowing plant/payoff tag (excluded from media prompts).',
    )
    cameraMovementKind: CameraMovementKind | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Director-only camera motion complexity: static, single, or compound.',
    )
    beatKind: Literal['reaction', 'action', 'hold'] | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description='Silent micro-reaction, substantial action or intentional sustained composition.',
    )
    dominantSubjectKey: str | None = Field(
        default=None, max_length=120, exclude_if=lambda value: value is None,
        description='Primary visible subject at the cut, independent of the speaking role.',
    )
    propTransitions: tuple[PropTransition, ...] = Field(
        default=(), exclude_if=lambda value: not value,
        description='Physical changes to registered objects completed within this shot.',
    )
    beatGroupId: str | None = Field(
        default=None,
        max_length=80,
        exclude_if=lambda value: value is None,
        description='Optional dramatic beat unit ID grouping 2–5 shots into a cohesive Multi-Shot Clip.',
    )
    blockingPosition: str | None = Field(
        default=None,
        max_length=400,
        exclude_if=lambda value: value is None,
        description='Concrete spatial zone and in-frame/off-frame entry coordinate for 4+5 Scene & Blocking.',
    )
    facingDirection: str | None = Field(
        default=None,
        max_length=300,
        exclude_if=lambda value: value is None,
        description='Concrete facing direction, eyeline axis, and relative height/depth relation.',
    )
    shotProse: str | None = Field(
        default=None,
        max_length=10000,
        exclude_if=lambda value: value is None,
        description='Cohesive single-flow film-literature shot description replacing mechanical semicolon stitching.',
    )
    clipSceneBlocking: str | None = Field(
        default=None,
        max_length=10000,
        exclude_if=lambda value: value is None,
        description='Optional LLM-direct finished 4+5 【场景与落位】 / [Scene & Blocking] authored for the clip opening at this shot.',
    )
    clipAudioDirection: str | None = Field(
        default=None,
        max_length=4000,
        exclude_if=lambda value: value is None,
        description='Optional LLM-direct finished layered 【声音要求】 / [Audio Direction] authored for the clip opening at this shot.',
    )

    @model_validator(mode='before')
    @classmethod
    def accept_screen_text_alias(cls, value: Any) -> Any:
        if isinstance(value, dict) and 'screenText' in value:
            copied = dict(value)
            screen_txt = copied.pop('screenText')
            if not copied.get('overlayText') and isinstance(screen_txt, str) and screen_txt.strip():
                copied['overlayText'] = screen_txt.strip()
            return copied
        return value

    def _reconcile_detached_props_with_keys(self, known_keys: Iterable[str] = ()) -> Shot:
        if not self.excludedPropKeys:
            return self
        known_tuple = tuple(known_keys)
        normalized_excluded = tuple(
            dict.fromkeys(
                norm
                for raw in self.excludedPropKeys
                if (norm := strip_at_prefix(raw, known_tuple))
            )
        )
        updates: dict[str, Any] = {}
        if normalized_excluded != self.excludedPropKeys:
            updates['excludedPropKeys'] = normalized_excluded
        excluded = set(normalized_excluded)
        if not excluded:
            return self.model_copy(update=updates) if updates else self
        effective_known = tuple(dict.fromkeys([*known_tuple, *normalized_excluded]))
        for field in ('propKeys', 'propStateRefs', 'propTransitions'):
            refs = getattr(self, field)
            kept = tuple(
                r
                for r in refs
                if strip_at_prefix(r if isinstance(r, str) else r.assetKey, effective_known) not in excluded
            )
            if len(kept) != len(refs):
                updates[field] = kept
        if strip_at_prefix(self.dominantSubjectKey, effective_known) in excluded:
            updates['dominantSubjectKey'] = None
        if self.pinnedAssetRevisions:
            kept_revs = {
                k: v
                for k, v in self.pinnedAssetRevisions.items()
                if strip_at_prefix(k, effective_known) not in excluded
            }
            if len(kept_revs) != len(self.pinnedAssetRevisions):
                updates['pinnedAssetRevisions'] = kept_revs
        return self.model_copy(update=updates) if updates else self

    def reconcile_detached_props(self, known_keys: Iterable[str] = ()) -> Shot:
        return self._reconcile_detached_props_with_keys(known_keys)

    @property
    def screenText(self) -> str | None:
        return self.overlayText


class ExpectedSpokenLineSpec(Contract):
    segmentId: str = Field(min_length=1, max_length=64, description='Source segment ID such as seg_029.')
    locator: str | None = Field(
        default=None,
        max_length=100,
        exclude_if=lambda value: value is None,
        description='Optional source line or cell locator.',
    )
    speaker: str | None = Field(
        default=None,
        max_length=120,
        exclude_if=lambda value: value is None,
        description='Optional normalized speaker label from source script.',
    )
    line: str = Field(min_length=1, max_length=4000, description='Verbatim spoken line from source script.')


class Scene(Contract):
    title: Identifier = Field(description='Scene heading.')
    shots: tuple[Shot, ...] = Field(min_length=1, description='Shots in playback order.')
    sceneId: str | None = Field(
        default=None,
        max_length=64,
        exclude_if=lambda value: value is None,
        description='Frozen scene identifier such as 1-1.',
    )


class Storyboard(Contract):
    title: Identifier = Field(description='Title for the overview card.')
    overview: str = Field(pattern=r'\S', description='Story and assumptions.')
    scenes: tuple[Scene, ...] = Field(min_length=1, description='Scenes in playback order.')
    style: DramaStyleSpec | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Optional global aspect ratio, style, and default model configuration.',
    )
    assets: tuple[DramaAssetSpec, ...] = Field(
        default=(),
        exclude_if=lambda value: not value,
        description='Optional required character, scene, and prop asset manifest.',
    )
    episodeId: str = Field(
        default='1',
        max_length=32,
        exclude_if=lambda value: value == '1',
        description='Episode identifier prefix for three-tier frozen addressing.',
    )
    idsFrozen: bool = Field(
        default=False,
        exclude_if=lambda value: not value,
        description='When true, shot and segment edits use patch IDs (a/b) without destructive renumbering.',
    )
    l1Constitution: L1Constitution | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Project-level L1 constitution capped at <= 300 chars.',
    )
    l3Segments: tuple[L3Segment, ...] = Field(
        default=(),
        exclude_if=lambda value: not value,
        description='Zero-camera L3 narrative & emotional beat segments.',
    )
    expectedBeatSources: tuple[Citation, ...] = Field(
        default=(),
        exclude_if=lambda value: not value,
        description='Ordered source action and dialogue citations, independent of generated shots.',
    )
    expectedSpokenLines: tuple[ExpectedSpokenLineSpec, ...] = Field(
        default=(),
        exclude_if=lambda value: not value,
        description='Ordered source spoken lines for honest Chain 1 dialogue completeness verification.',
    )
    visualMotifPolarity: str | None = Field(
        default=None,
        max_length=240,
        exclude_if=lambda value: value is None,
        description='Director-only filmable material/color/geometry contrast & progression note.',
    )

    def _reconcile_shots_with_registry(self) -> Storyboard:
        known_tuple = tuple(asset.key for asset in self.assets)
        scenes_changed = False
        reconciled_scenes: list[Scene] = []
        for scene in self.scenes:
            shots_changed = False
            reconciled_shots: list[Shot] = []
            for shot in scene.shots:
                if shot.excludedPropKeys:
                    next_shot = shot._reconcile_detached_props_with_keys(known_tuple)
                    if next_shot is not shot:
                        shots_changed = True
                    reconciled_shots.append(next_shot)
                else:
                    reconciled_shots.append(shot)
            if shots_changed:
                scenes_changed = True
                reconciled_scenes.append(scene.model_copy(update={'shots': tuple(reconciled_shots)}))
            else:
                reconciled_scenes.append(scene)
        if scenes_changed:
            object.__setattr__(self, 'scenes', tuple(reconciled_scenes))
        return self

    @model_validator(mode='after')
    def unique_keys(self):
        known_keys = [asset.key for asset in self.assets]
        unique(known_keys, 'drama asset keys')
        self._reconcile_shots_with_registry()
        all_shots = [shot for scene in self.scenes for shot in scene.shots]
        effective_keys = [effective_shot_key(shot, idx) for idx, shot in enumerate(all_shots, 1)]
        if len(set(effective_keys)) != len(effective_keys):
            raise ValueError(contract_text('storyboard_shot_key_duplicate'))
        return self

    def model_copy(self, *, update: dict[str, Any] | None = None, deep: bool = False) -> Storyboard:
        copied = super().model_copy(update=update, deep=deep)
        if update and ('scenes' in update or 'assets' in update):
            copied._reconcile_shots_with_registry()
        return copied

    @property
    def totalDurationMs(self) -> int:
        return sum(sh.durationMs for sc in self.scenes for sh in sc.shots)

    @property
    def formattedDuration(self) -> str:
        return format_mm_ss(self.totalDurationMs)


class DialogueTimingWarning(Contract):
    shotIndex: PositiveInt = Field(description='One-based shot index across all scenes.')
    sceneIndex: PositiveInt = Field(description='One-based scene index.')
    sceneTitle: str = Field(description='Scene heading containing this shot.')
    shotNumber: str = Field(description='Original shot number label.')
    shotKey: Identifier = Field(description='Effective shot key.')
    speakerKey: str | None = Field(default=None, description='Speaking character key, when known.')
    dialogue: str = Field(description='Spoken dialogue text that exceeds the allotted shot duration.')
    durationMs: PositiveInt = Field(description='Current allotted shot duration in milliseconds.')
    estimatedDurationMs: PositiveInt = Field(
        description='Estimated speaking duration in milliseconds (3.5 CJK chars/s, 2.5 English words/s).'
    )
    recommendedDurationMs: PositiveInt = Field(
        description='Recommended shot duration in milliseconds rounded up to 500 ms.'
    )
    overflowMs: PositiveInt = Field(description='Milliseconds by which estimated speaking duration exceeds durationMs.')


class StoryboardBreakdownMeta(Contract):
    engine: StoryboardBreakdownEngine = Field(
        description='Actual breakdown engine used: llm, rule_fallback, or rule.',
    )
    modelConfigId: UUID | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description='Configured language model UUID used or attempted for LLM breakdown.',
    )
    modelName: str | None = Field(
        default=None,
        description='User-visible language model identifier when an LLM was used or attempted.',
    )
    harnessValidated: bool = Field(
        default=True,
        description='Whether deterministic source anchoring, asset closure, and pacing checks passed.',
    )
    repairAttempts: int = Field(
        default=0,
        ge=0,
        description='Number of automatic validation-repair retries executed.',
    )
    notes: tuple[str, ...] = Field(
        default=(),
        description='Human-readable bilingual audit or fallback notes from the breakdown harness.',
    )


class ShotChange(Contract):
    itemId: UUID = Field(description='Placed shot ID in the confirmed storyboard.')
    text: str = Field(pattern=r'\S', description='Full proposed Markdown, including source notes.')
    resolvedRevision: int | None = Field(
        default=None,
        strict=True,
        gt=0,
        description='Current shot revision whose text conflict the user clarified.',
    )


class StoryboardRevision(Contract):
    changes: tuple[ShotChange, ...] = Field(min_length=1, max_length=12, description='Text changes in this review.')


_STORYBOARD_ERROR_STATUS = {
    'storyboard_llm_unconfigured': 409,
}


def storyboard_error(code: str, locale: str | None = None, **fields: object):
    _ = locale
    status = _STORYBOARD_ERROR_STATUS.get(code, 422)
    return ProjectError(contract_text(code, **fields), status, code=code)


def timed(title: str, ms: int) -> str:
    return f'{title} · {ms / 1000:.3f}'.rstrip('0').rstrip('.') + ' s'


def sanitize_shot_key(raw: str, fallback: str) -> str:
    cleaned = re.sub(r'[^A-Za-z0-9_\-\u4e00-\u9fff]+', '_', (raw or '').strip()).strip('_')
    return (cleaned or fallback)[:96]


def effective_shot_key(shot: Shot, global_index: int) -> str:
    fallback = f'{global_index:02d}'
    if shot.shotKey:
        return sanitize_shot_key(shot.shotKey, f'shot_{global_index:03d}')
    cleaned = sanitize_shot_key(shot.number, fallback)
    return f'shot_{global_index:03d}_{cleaned}'[:96]


def static_opening_frame(frame: str | None, prose: str | None = None) -> str:
    """Keep a motion paragraph or an explicit time sequence out of still-image prompts."""
    opening = re.split(
        r'(?:[，。；,.;]\s*|\s+)(?:随后|接着|继而|紧接着|之后|然后|(?:and\s+)?then\b|afterwards?\b)',
        (frame or '').strip(), maxsplit=1, flags=re.I,
    )[0]
    return '' if prose and opening == prose.strip() else opening


def storyboard_clip_bounds_ms(plan: Storyboard) -> tuple[int, int]:
    l1, style = plan.l1Constitution, plan.style
    min_ms = l1.minClipDurationSec * 1000 if l1 else 4000
    max_ms = l1.maxClipDurationSec * 1000 if l1 else 15000
    min_explicit = l1 is not None
    max_explicit = l1 is not None
    if style:
        if 'minClipDurationMs' in style.model_fields_set:
            min_ms = style.minClipDurationMs
            min_explicit = True
        if 'maxClipDurationMs' in style.model_fields_set:
            max_ms = style.maxClipDurationMs
            max_explicit = True
    if not min_explicit and max_explicit and min_ms > max_ms:
        min_ms = max_ms
    elif not max_explicit and min_explicit and min_ms > max_ms:
        max_ms = min_ms
    if min_ms > max_ms:
        raise ValueError(f'minClipDurationMs ({min_ms}) must not exceed maxClipDurationMs ({max_ms})')
    return min_ms, max_ms


def with_derived_timecodes(plan: Storyboard) -> Storyboard:
    """Recompute cascading MM:SS `startTimecode` and dual-track `compileClipDurationMs` across all shots."""
    min_ms, max_ms = storyboard_clip_bounds_ms(plan)
    running_ms = 0
    new_scenes: list[Scene] = []
    for sc_idx, sc in enumerate(plan.scenes, 1):
        sc_id = sc.sceneId or f'{plan.episodeId}-{sc_idx}'
        updated_shots: list[Shot] = []
        for sh in sc.shots:
            tc = format_mm_ss(running_ms)
            clip_ms = compute_compile_clip_duration_ms(
                sh.durationMs, min_clip_ms=min_ms, max_clip_ms=max_ms
            )
            running_ms += sh.durationMs
            updated_shots.append(
                sh.model_copy(
                    update={
                        'sceneId': sh.sceneId or sc_id,
                        'startTimecode': tc,
                        'compileClipDurationMs': clip_ms,
                    }
                )
            )
        new_scenes.append(sc.model_copy(update={'sceneId': sc.sceneId or sc_id, 'shots': tuple(updated_shots)}))
    return plan.model_copy(update={'scenes': tuple(new_scenes)})


def strip_leading_speaker_prefix(raw_line: str, speaker_names: Iterable[str] = ()) -> str:
    """Strip any leading `'Speaker:'` or `'Speaker (tone):'` prefix inside a spoken line or quote."""
    if not raw_line:
        return ''
    cleaned = raw_line.strip().strip('"\'“”')
    candidate_names = sorted({n.strip() for n in speaker_names if n and n.strip()}, key=len, reverse=True)
    for name in candidate_names:
        short_parts = [p.strip() for p in re.split(r'[·・\s]+', name) if len(p.strip()) >= 2]
        for cand in (name, *short_parts):
            cleaned = re.sub(
                rf'^{re.escape(cand)}(?:\s*[（(][^()（）]{{1,40}}[）)])?\s*[:：]\s*',
                '',
                cleaned,
            ).strip().strip('"\'“”')
    m_generic = re.match(
        r'^(?P<head>[A-Za-z\u4e00-\u9fff·・]{1,16})(?:\s*[（(][^()（）]{1,36}[）)])?\s*[:：]\s*(?P<rest>.+)$',
        cleaned,
    )
    if m_generic and not any(ch in m_generic.group('head') for ch in '，,。！？!?'):
        head_low = m_generic.group('head').lower()
        if head_low not in {'注意', '提示', '时间', '地点', 'note', 'time', 'warning'}:
            cleaned = m_generic.group('rest').strip().strip('"\'“”')
    return cleaned


def parse_structured_dialogue_cell(
    raw_cell: str | None,
    *,
    known_char_key_by_name: dict[str, str] | None = None,
) -> ShotDialogueSpec | None:
    """Parse a structured dialogue cell (supporting multiline `Speaker(emotion/续/画外)\\nLine` or `Speaker: Line`)."""
    if not raw_cell:
        return None
    cleaned = raw_cell.strip().strip('"')
    if cleaned.startswith('“') and cleaned.endswith('”') and '\n' not in cleaned:
        cleaned = cleaned[1:-1].strip()
    if not cleaned or cleaned in {'—', '-', '无', '（无）', '(无)', 'None', 'null'}:
        return None

    speaker_label: str | None = None
    modifier_raw = ''
    spoken_line = cleaned

    lines = [ln.strip() for ln in cleaned.replace('\r\n', '\n').split('\n') if ln.strip()]
    if len(lines) >= 2 and not any(ch in lines[0] for ch in '。！？!?，,'):
        first = lines[0]
        m_head = re.match(r'^(?P<sp>[^:：（()）]{1,24}?)\s*(?:[（(](?P<mod>[^()（）]{1,60})[）)])?\s*[:：]?$', first)
        if m_head:
            speaker_label = m_head.group('sp').strip()
            modifier_raw = (m_head.group('mod') or '').strip()
            spoken_line = ' '.join(lines[1:]).strip()
    if speaker_label is None:
        m_cell = _RAW_DIALOGUE_CELL_RE.match(cleaned)
        if m_cell:
            cand_sp = m_cell.group('speaker').strip()
            if len(cand_sp) <= 20 and not any(ch in cand_sp for ch in '。！？!?,，'):
                speaker_label = cand_sp
                modifier_raw = (m_cell.group('mod') or '').strip()
                spoken_line = m_cell.group('body').strip()

    is_cont = '续' in modifier_raw or bool(re.search(r'\bcont\.?\b', modifier_raw, re.IGNORECASE))
    if '画外' in modifier_raw or re.search(r'\b(?:o\.?s\.?|off[-\s]?screen)\b', modifier_raw, re.IGNORECASE):
        delivery: DialogueDeliveryMode = 'off_screen'
    elif (
        '旁白' in modifier_raw
        or '独白' in modifier_raw
        or '内心' in modifier_raw
        or (speaker_label and speaker_label in {'旁白', '画外音', 'Narrator', 'VO', 'V.O.'})
        or re.search(r'\b(?:v\.?o\.?|voiceover)\b', modifier_raw, re.IGNORECASE)
    ):
        delivery = 'voiceover'
    else:
        delivery = 'on_screen'

    tone_parts = [
        tok.strip()
        for tok in re.split(r'[，,、/]+', modifier_raw)
        if tok.strip() and tok.strip() not in {'续', '画外', '画外续', '旁白'}
    ]
    cleaned_tones: list[str] = []
    for tp in tone_parts:
        t_clean = tp.replace('画外续', '').replace('画外', '').strip(' ，,')
        if t_clean and t_clean != '续':
            cleaned_tones.append(t_clean)
    emotion_tone = '，'.join(cleaned_tones) or None

    pure_line = _INLINE_PAREN_RE.sub('', spoken_line).strip().strip('“”"')
    if speaker_label:
        pure_line = strip_leading_speaker_prefix(pure_line, (speaker_label,))
    speaker_ref: str | None = None
    if speaker_label and known_char_key_by_name is not None:
        norm = speaker_label.strip().lower()
        if norm in known_char_key_by_name:
            speaker_ref = ensure_at_prefix(known_char_key_by_name[norm])
        elif not is_collective_ensemble_label(speaker_label) and speaker_label not in {'旁白', '画外音', 'Narrator', 'VO', 'Voiceover'}:
            speaker_ref = f'@unregistered:{speaker_label}'

    return ShotDialogueSpec(
        speakerRef=speaker_ref,
        speakerLabel=speaker_label,
        emotionTone=emotion_tone,
        deliveryMode=delivery,
        isContinuation=is_cont,
        line=pure_line,
        rawCell=raw_cell.strip(),
    )


def extract_dialogue_turns(
    shot: Any,
    assets_by_key: Mapping[str, Any],
    *,
    locale: str = 'zh-CN',
) -> tuple[DialogueTurn, ...]:
    """Extract normalized `DialogueTurn` objects from `shot`, stripping all leading `'Speaker:'` prefixes inside `text`."""
    is_en = locale == 'en-US'
    dspec: ShotDialogueSpec | None = getattr(shot, 'dialogueSpec', None)
    if dspec is None and getattr(shot, 'dialogue', None):
        dspec = parse_structured_dialogue_cell(shot.dialogue)
    if dspec is None or not (dspec.line or '').strip():
        return ()

    all_char_names = [
        str(a.name).strip()
        for a in assets_by_key.values()
        if getattr(a, 'kind', None) == 'character' and getattr(a, 'name', None)
    ]
    char_by_norm_name: dict[str, Any] = {}
    for a in assets_by_key.values():
        if getattr(a, 'kind', None) == 'character' and getattr(a, 'name', None):
            nm = str(a.name).strip()
            char_by_norm_name[nm.lower()] = a
            for sp in re.split(r'[·・\s]+', nm):
                if len(sp.strip()) >= 2:
                    char_by_norm_name.setdefault(sp.strip().lower(), a)

    known_keys = tuple(assets_by_key.keys())
    primary_key = (
        strip_at_prefix(dspec.speakerRef or '', known_keys)
        if dspec.speakerRef
        else strip_at_prefix(getattr(shot, 'speakerKey', None) or '', known_keys)
    )
    if primary_key.startswith('unregistered:'):
        primary_asset = None
        primary_name = primary_key.partition(':')[2].strip()
    else:
        primary_asset = assets_by_key.get(primary_key) if primary_key else None
        primary_name = (
            str(primary_asset.name).strip()
            if primary_asset is not None
            else clean_and_expand_prose(dspec.speakerLabel or '', assets_by_key, locale=locale)
        )
    if not primary_name:
        primary_name = 'Speaker' if is_en else '说话人'

    primary_tone = clean_and_expand_prose(dspec.emotionTone or '', assets_by_key, locale=locale) or None
    expanded_raw = resolve_at_entity_tokens(dspec.line.strip(), assets_by_key, locale=locale)

    raw_segments = (
        [seg.strip() for seg in expanded_raw.split(' / ') if seg.strip()]
        if ' / ' in expanded_raw
        else [expanded_raw]
    )
    turns: list[DialogueTurn] = []
    for seg in raw_segments:
        m_seg = re.match(
            r'^(?P<sp>[A-Za-z0-9_\u4e00-\u9fff·・]{1,20})(?:\s*[（(](?P<mod>[^()（）]{1,36})[）)])?\s*[:：]\s*(?P<txt>.+)$',
            seg,
        )
        if m_seg and len(raw_segments) > 1:
            t_sp_raw = m_seg.group('sp').strip()
            matched_char = char_by_norm_name.get(t_sp_raw.lower())
            t_key = matched_char.key if matched_char is not None else None
            t_name = str(matched_char.name).strip() if matched_char is not None else t_sp_raw
            t_mod = (m_seg.group('mod') or '').strip()
            t_mode: DialogueDeliveryMode = (
                'off_screen'
                if ('画外' in t_mod or 'off-screen' in t_mod.lower())
                else 'voiceover'
                if ('旁白' in t_mod or 'voiceover' in t_mod.lower())
                else dspec.deliveryMode
            )
            t_tone = clean_and_expand_prose(
                re.sub(r'(?:画外续|画外|旁白|续)', '', t_mod).strip(' ，,'),
                assets_by_key,
                locale=locale,
            ) or primary_tone
            pure_txt = strip_leading_speaker_prefix(m_seg.group('txt'), (*all_char_names, t_name, primary_name))
            if pure_txt:
                turns.append(
                    DialogueTurn(
                        speakerKey=t_key,
                        speakerName=t_name,
                        emotionTone=t_tone,
                        deliveryMode=t_mode,
                        offScreen=(t_mode != 'on_screen'),
                        isContinuation=('续' in t_mod or dspec.isContinuation),
                        text=pure_txt,
                    )
                )
        else:
            pure_txt = strip_leading_speaker_prefix(seg, (*all_char_names, primary_name))
            if pure_txt:
                turns.append(
                    DialogueTurn(
                        speakerKey=primary_asset.key if primary_asset is not None else (primary_key or None),
                        speakerName=primary_name,
                        emotionTone=primary_tone,
                        deliveryMode=dspec.deliveryMode,
                        offScreen=(dspec.deliveryMode != 'on_screen'),
                        isContinuation=dspec.isContinuation,
                        text=pure_txt,
                    )
                )
    return tuple(turns)


def extract_pure_spoken_text(dialogue_spec: ShotDialogueSpec | None, fallback_dialogue: str | None) -> str:
    if dialogue_spec is not None and dialogue_spec.line.strip():
        raw = _INLINE_PAREN_RE.sub('', dialogue_spec.line).strip()
        speakers = (dialogue_spec.speakerLabel,) if dialogue_spec.speakerLabel else ()
        return strip_leading_speaker_prefix(raw, speakers)
    if not fallback_dialogue:
        return ''
    parsed = parse_structured_dialogue_cell(fallback_dialogue)
    if parsed is not None and parsed.line.strip():
        return parsed.line.strip()
    return strip_leading_speaker_prefix(_INLINE_PAREN_RE.sub('', fallback_dialogue).strip())


def count_spoken_units(pure_line: str) -> tuple[int, int]:
    """Return `(hanzi_count, english_word_count)` on pure spoken text."""
    if not pure_line:
        return 0, 0
    return len(_HANZI_RE.findall(pure_line)), len(_EN_WORD_RE.findall(pure_line))


def collect_shot_referenced_asset_keys(
    shot: Any,
    *,
    known_asset_keys: Iterable[str] = (),
) -> list[str]:
    """Return ordered distinct L2 asset keys referenced by `shot` (CJK-safe, excluding `@unregistered:*`)."""
    base_known = tuple(known_asset_keys)
    excluded = {
        norm
        for raw in (getattr(shot, 'excludedPropKeys', ()) or ())
        if (norm := strip_at_prefix(raw, base_known))
    }
    known_pool: set[str] = set(base_known) | excluded
    keys: list[str] = []

    def _add(raw: str | None):
        k = strip_at_prefix(raw, known_pool)
        if k and not k.startswith('unregistered:') and k not in keys:
            keys.append(k)
            known_pool.add(k)

    for sref in getattr(shot, 'subjectRefs', ()) or ():
        _add(sref.assetKey)
    for cref in getattr(shot, 'counterpartRefs', ()) or ():
        _add(cref)
    env_ref = getattr(shot, 'environmentRef', None)
    if env_ref is not None:
        _add(env_ref.assetKey)
    for pref in getattr(shot, 'propStateRefs', ()) or ():
        _add(pref.assetKey)
    dlg_spec = getattr(shot, 'dialogueSpec', None)
    if dlg_spec is not None and dlg_spec.speakerRef:
        _add(dlg_spec.speakerRef)
    for ck in getattr(shot, 'characterKeys', ()) or ():
        _add(ck)
    _add(getattr(shot, 'sceneKey', None))
    for pk in getattr(shot, 'propKeys', ()) or ():
        _add(pk)
    _add(getattr(shot, 'speakerKey', None))
    _add(getattr(shot, 'dominantSubjectKey', None))
    for move in getattr(shot, 'propTransitions', ()):
        _add(move.assetKey)
        _add(move.holderRef)
    ftag = getattr(shot, 'foreshadowingTag', None)
    if ftag is not None and getattr(ftag, 'assetKey', None):
        _add(ftag.assetKey)

    for field_txt in (
        getattr(shot, 'firstFrame', None),
        getattr(shot, 'actionAndLanding', None),
        getattr(shot, 'shotProse', None),
        getattr(shot, 'clipSceneBlocking', None),
        getattr(shot, 'blockingPosition', None),
        getattr(shot, 'facingDirection', None),
        getattr(shot, 'lighting', None),
        getattr(shot, 'cameraMove', None),
    ):
        if field_txt:
            for tok in scan_at_entity_keys(field_txt, known_pool):
                _add(tok)
    return [key for key in keys if key not in excluded]


def mentions_character_name(text: str, name: str) -> bool:
    return bool(name and re.search(rf'(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])', text, re.IGNORECASE))


def resolve_shot_frame_presence(
    shot: Any,
    participating_char_keys: Iterable[str],
    assets_by_key: Mapping[str, Any],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Partition `participating_char_keys` into `(in_frame_keys, off_frame_keys)` for `shot`."""
    known_keys = tuple(assets_by_key.keys())
    in_frame: list[str] = []
    for sref in getattr(shot, 'subjectRefs', ()) or ():
        k = strip_at_prefix(sref.assetKey, known_keys)
        if k in assets_by_key and getattr(assets_by_key[k], 'kind', None) == 'character' and k not in in_frame:
            in_frame.append(k)
    for cref in getattr(shot, 'counterpartRefs', ()) or ():
        k = strip_at_prefix(cref, known_keys)
        if k in assets_by_key and getattr(assets_by_key[k], 'kind', None) == 'character' and k not in in_frame:
            in_frame.append(k)

    dspec: ShotDialogueSpec | None = getattr(shot, 'dialogueSpec', None)
    off_speaker_key = ''
    if dspec is not None and dspec.deliveryMode in {'off_screen', 'voiceover'} and dspec.speakerRef:
        off_speaker_key = strip_at_prefix(dspec.speakerRef, known_keys)

    ff_raw = (getattr(shot, 'firstFrame', None) or getattr(shot, 'visualPrompt', None) or '').strip()
    frame_keys = {strip_at_prefix(tok, assets_by_key) for tok in scan_at_entity_keys(ff_raw, assets_by_key)}

    def mentioned_in_frame(ck: str) -> bool:
        return ck in frame_keys or mentions_character_name(ff_raw, str(assets_by_key[ck].name))

    if not in_frame:
        cast = {strip_at_prefix(c, known_keys) for c in (getattr(shot, 'characterKeys', ()) or ())}
        for ck in participating_char_keys:
            if getattr(assets_by_key.get(ck), 'kind', None) != 'character':
                continue
            if (ck in cast and ck != off_speaker_key) or mentioned_in_frame(ck):
                in_frame.append(ck)

    if off_speaker_key and off_speaker_key in in_frame:
        explicitly_in_subj = any(strip_at_prefix(sr.assetKey, known_keys) == off_speaker_key for sr in (getattr(shot, 'subjectRefs', ()) or ()))
        if not explicitly_in_subj and not mentioned_in_frame(off_speaker_key):
            in_frame.remove(off_speaker_key)

    off_frame = [
        ck for ck in participating_char_keys
        if ck not in in_frame and ck in assets_by_key and getattr(assets_by_key[ck], 'kind', None) == 'character'
    ]
    return tuple(in_frame), tuple(off_frame)


_STATIC_CAMERA_TERMS = frozenset(
    {'', '固定', '锁机位', '固定机位', '静止', '定机', 'static', 'fixed', 'fixed camera', 'locked', 'lock-off', 'none'}
)
_COMPOUND_CAMERA_RE = re.compile(
    r'(?:推.*(?:摇|移|绕|跟)|拉.*(?:摇|移|绕|升)|跟.*(?:摇|推|绕|切焦|移焦)|环绕.*(?:推|拉|升)|摇.*(?:推|拉|移焦)|'
    r'\b(?:push|dolly|track|pan|tilt|crane|orbit)\b.*\b(?:then|while|and)\b.*\b(?:push|dolly|track|pan|tilt|crane|orbit|rack\s+focus)\b)',
    re.IGNORECASE,
)


def infer_camera_movement_kind(shot: Any) -> CameraMovementKind:
    """Return explicit `shot.cameraMovementKind` or infer `static | single | compound` from `cameraMove`."""
    explicit = getattr(shot, 'cameraMovementKind', None)
    if explicit in {'static', 'single', 'compound'}:
        return explicit
    raw = (getattr(shot, 'cameraMove', None) or '').strip()
    if not raw or raw.rstrip('。.').lower() in _STATIC_CAMERA_TERMS:
        return 'static'
    if _COMPOUND_CAMERA_RE.search(raw) or len([p for p in re.split(r'[，,；;→]+', raw) if p.strip()]) >= 3:
        return 'compound'
    return 'single'


def infer_shot_tension_intensity(shot: Any, segment: L3Segment | None = None) -> int:
    """Return explicit `shot.tensionIntensity` (`1..10`) or derive a sensible baseline from `segmentArchetype` / `L3Segment.function`."""
    explicit = getattr(shot, 'tensionIntensity', None)
    if isinstance(explicit, int) and 1 <= explicit <= 10:
        return explicit
    arch = getattr(shot, 'segmentArchetype', None) or (getattr(segment, 'segmentArchetype', None) if segment is not None else None)
    if arch == 'climax':
        return 9
    if arch == 'suspense':
        return 7
    if arch == 'clash':
        return 6
    if arch == 'establish':
        return 3
    fn = getattr(segment, 'function', None) if segment is not None else None
    if fn in {'反转', '收尾钩', 'reversal', 'cliffhanger'}:
        return 8
    if fn in {'钩子', '升级', 'hook', 'escalation'}:
        return 7
    if fn in {'冲突', 'conflict'}:
        return 6
    if fn in {'铺垫', 'setup'}:
        return 3
    return 6


CHINESE_CHARS_PER_SECOND = 3.5
ENGLISH_WORDS_PER_SECOND = 2.5


def estimate_dialogue_duration_ms(dialogue: str) -> int:
    """Estimate spoken dialogue duration at natural short-drama delivery (3.5 CJK chars/s, 2.5 Latin words/s)."""
    cleaned = (dialogue or '').strip()
    if not cleaned:
        return 0
    cjk_chars = len(_CJK_OR_DIGIT_RE.findall(cleaned))
    latin_words = len(_LATIN_WORD_RE.findall(cleaned))
    if cjk_chars == 0 and latin_words == 0:
        return 0
    seconds = (cjk_chars / CHINESE_CHARS_PER_SECOND) + (latin_words / ENGLISH_WORDS_PER_SECOND)
    return max(1, math.ceil(seconds * 1000))


def extract_shot_dialogue(shot: Shot) -> str:
    """Return explicit shot.dialogue, or infer spoken lines from structured shot text when clearly tagged."""
    if shot.dialogueSpec is not None and shot.dialogueSpec.line.strip():
        return strip_leading_speaker_prefix(
            shot.dialogueSpec.line.strip(),
            (shot.dialogueSpec.speakerLabel,) if shot.dialogueSpec.speakerLabel else (),
        )
    if shot.dialogue is not None:
        return shot.dialogue.strip()
    lines: list[str] = []
    for raw in shot.text.splitlines():
        line = raw.strip()
        if not line or line.startswith(('△', '▲', '【', '[')):
            continue
        tagged = _DIALOGUE_TAG_RE.match(line)
        if tagged:
            body = tagged.group(1).strip().strip('“”"\'')
            if body and body not in {'无', '（无）', '(无)', 'None', 'none', '—', '-'}:
                lines.append(body)
            continue
        if _META_PREFIX_RE.match(line) or re.match(r'^https?://', line, re.IGNORECASE):
            continue
        speaker_match = _SPEAKER_LINE_RE.match(line)
        if speaker_match:
            body = speaker_match.group(2).strip().strip('“”"\'')
            if body:
                lines.append(body)
    return ' '.join(lines).strip()


_MICRO_REACTION = re.compile(
    r'微反应|微表情|打量|瞥|眨眼|凝视|注视|盯着|盯住|望向|望着|看向|看着|看了?一眼|垂眸|抬眼|垂眼|低头看|扫视|抬眉|皱眉|'
    r'目光|视线|眼神|眸光|眉梢|眼角|嘴角|唇角|抿唇|握拳|攥拳|攥紧拳|握紧拳|'
    r'\b(?:glanc\w*|gaz\w*|blink\w*|smirk\w*|squint\w*|flinch\w*|frown\w*|'
    r'(?:looks?|stares?) (?:at|down|up|toward\w*)|eyes? (?:narrow|widen|shift|flick|dart)\w*|'
    r'(?:mouth|lips?|brows?|fists?) (?:twitch|curl|lift|tighten|clench)\w*|clench\w* (?:\w+ )?fists?)\b',
    re.I,
)
_PHYSICAL_ACTION = re.compile(
    r'走[向近进出到过开上下]|迈[步出下上]|起身|站起|转身|奔|冲[向出进]|跑|跃|跳[起过下出]|挥|推开|拉开|拾起|拿起|'
    r'取下|放下|抱起|掐住|推倒|拽|挥动|夺[取过走]|跌倒|摔|撞|坠|滑落|爆炸|'
    r'\b(?:walk|step|stride|run|rush|leap|jump|sprint|lunge|stand|rise|push|pull|grab|lift|drop|tumble|fall|'
    r'strike|throw|opens|closes|explode)\w*\b|\bpicks? up\b',
    re.I,
)


def is_silent_reaction(shot: Shot) -> bool:
    """Explicit motion and holds take precedence over inferred gestures."""
    if shot.beatKind in {'action', 'hold'}:
        return False
    if shot.propTransitions or extract_shot_dialogue(shot):
        return False
    subject = dominant_subject_key(shot)
    if (not subject or subject in shot.propKeys
            or any(strip_at_prefix(p.assetKey) == subject for p in shot.propStateRefs)):
        return False
    if shot.beatKind == 'reaction':
        return True
    action = shot.actionAndLanding or shot.motionPrompt
    motion = ' '.join(filter(None, (action, shot.shotProse)))
    motion = motion or shot.firstFrame or shot.visualPrompt or shot.text
    return bool(_MICRO_REACTION.search(action or motion) and not _PHYSICAL_ACTION.search(motion))


def framing_scale_rank(shot: Shot, *, landing: bool = False) -> int | None:
    """Read the departing or arriving size of a reframing shot."""
    framing = shot.shotSizeAndAngle or shot.shotSize or (shot.visualPrompt or shot.text)[:24]
    size = re.split(r'→|->|转为|变为|切至|\bto\b', framing.casefold())[-1 if landing else 0]
    size = size.replace('-', ' ')
    if re.search(r'大特写|extreme close|\becu\b', size):
        return 6
    if re.search(r'medium close|\bmcu\b', size):
        return 4
    if re.search(r'特写|close ?up|\bcu\b', size):
        return 5
    if '近景' in size:
        return 4
    if re.search(r'中全景|全身景|medium wide|full shot|\bmls\b', size):
        return 2
    if re.search(r'中景|\bmedium\b|\bms\b', size):
        return 3
    if re.search(r'远景|全景|\bwide\b|establishing|\be?ws\b', size):
        return 1
    return None


def dominant_subject_key(shot: Shot) -> str:
    if shot.dominantSubjectKey:
        subject = strip_at_prefix(shot.dominantSubjectKey)
        if subject == strip_at_prefix(shot.sceneKey) or (
            shot.environmentRef and subject == strip_at_prefix(shot.environmentRef.assetKey)
        ):
            return ''
        return subject
    if shot.subjectRefs:
        return strip_at_prefix(shot.subjectRefs[0].assetKey)
    if shot.dialogueSpec and shot.dialogueSpec.deliveryMode != 'on_screen':
        return ''
    if shot.dialogueSpec and shot.dialogueSpec.speakerRef:
        return strip_at_prefix(shot.dialogueSpec.speakerRef)
    return strip_at_prefix(shot.speakerKey or (shot.characterKeys[0] if len(shot.characterKeys) == 1 else ''))


def is_reaction_lead_in(shot: Shot, following: Shot) -> bool:
    if not is_silent_reaction(shot):
        return False
    subject = dominant_subject_key(shot)
    if not subject:
        return False
    speech = following.dialogueSpec
    if speech and speech.deliveryMode != 'on_screen':
        return False
    if extract_shot_dialogue(following):
        speaker = strip_at_prefix((speech.speakerRef if speech else None) or following.speakerKey)
        return speaker == subject
    actor = strip_at_prefix(following.subjectRefs[0].assetKey) if following.subjectRefs else None
    return following.beatKind == 'action' and subject in (dominant_subject_key(following), actor)


def fit_silent_reaction(shot: Shot, following: Shot | None = None, *, max_clip_ms: int | None = None) -> Shot:
    if (not following or (max_clip_ms is not None and max_clip_ms <= SINGLE_SHOT_MAX_MS)
            or not is_reaction_lead_in(shot, following)):
        return shot
    duration = min(2000, max(1200, shot.durationMs))
    if max_clip_ms:
        available = max_clip_ms - following.durationMs
        if 1200 <= available < duration:
            duration = available
    if shot.beatKind == 'reaction' and shot.durationMs == duration:
        return shot
    return shot.model_copy(update={'durationMs': duration, 'beatKind': 'reaction'})


def check_storyboard_dialogue_timing(plan: Storyboard) -> list[dict]:
    """Compute speech-duration overflow warnings across all shots without mutating the storyboard."""
    warnings: list[dict] = []
    global_idx = 0
    for scene_idx, scene in enumerate(plan.scenes, 1):
        for shot in scene.shots:
            global_idx += 1
            dialogue_text = extract_shot_dialogue(shot)
            if not dialogue_text:
                continue
            estimated_ms = estimate_dialogue_duration_ms(dialogue_text)
            if estimated_ms > shot.durationMs:
                recommended_ms = max(
                    shot.durationMs + 500,
                    int(math.ceil(estimated_ms / 500.0) * 500),
                )
                warnings.append(
                    DialogueTimingWarning(
                        shotIndex=global_idx,
                        sceneIndex=scene_idx,
                        sceneTitle=scene.title,
                        shotNumber=shot.number,
                        shotKey=effective_shot_key(shot, global_idx),
                        speakerKey=shot.speakerKey,
                        dialogue=dialogue_text,
                        durationMs=shot.durationMs,
                        estimatedDurationMs=estimated_ms,
                        recommendedDurationMs=recommended_ms,
                        overflowMs=estimated_ms - shot.durationMs,
                    ).model_dump(mode='json')
                )
    return warnings


def _dialogue_floor_ms(line: str, *, is_split_beat: bool = False) -> int:
    """Causal natural speaking floor (`3.5 CJK chars/s` or `2.5 English words/s` + concise beat margin)."""
    pure = (line or '').strip()
    if not pure:
        return 0
    cjk_chars = len(_CJK_OR_DIGIT_RE.findall(pure))
    latin_words = len(_LATIN_WORD_RE.findall(pure))
    if cjk_chars == 0 and latin_words == 0:
        return 0
    margin = 0.25 if is_split_beat else 0.5
    seconds = max(cjk_chars / 4.0 + margin, cjk_chars / CHINESE_CHARS_PER_SECOND) + latin_words / ENGLISH_WORDS_PER_SECOND
    min_floor = 2000 if is_split_beat else 2500
    return max(min_floor, int(math.ceil(seconds * 2.0) * 500))


def _dialogue_tighten_target_ms(line: str, *, is_split_beat: bool = False) -> int:
    """Natural crisp target when tightening an over-padded single-beat dialogue shot (`4.5 CJK/s`, `2.8 EN/s`)."""
    pure = (line or '').strip()
    if not pure:
        return 0
    cjk_chars = len(_CJK_OR_DIGIT_RE.findall(pure))
    latin_words = len(_LATIN_WORD_RE.findall(pure))
    if cjk_chars == 0 and latin_words == 0:
        return 0
    margin = 0.25 if is_split_beat else 0.35
    seconds = (cjk_chars / 4.5) + (latin_words / 2.8) + margin
    min_floor = 2000 if is_split_beat else 2500
    return max(min_floor, int(math.ceil(seconds * 2.0) * 500))


def split_dialogue_into_beat_chunks(
    line: str,
    *,
    max_subshot_ms: int = 7000,
    min_split_cjk_chars: int = 33,
    min_split_en_words: int = 21,
    max_clip_ms: int | None = None,
    first_budget_ms: int | None = None,
) -> list[str]:
    """Prefer whole lines, then punctuation, then word/character boundaries. Slice the original text verbatim."""
    if not line.strip():
        return []
    cjk, en = count_spoken_units(line)
    limit = min(max_subshot_ms, max_clip_ms or max_subshot_ms)
    if cjk < min_split_cjk_chars and en < min_split_en_words and _dialogue_floor_ms(line) < 8000:
        limit = max_clip_ms or limit
    chunks: list[str] = []
    remaining_limit = limit
    limit = min(limit, first_budget_ms or limit)
    while _dialogue_floor_ms(line, is_split_beat=bool(chunks)) > limit:
        cut = 0
        for pattern in (r'(?:[。！？!?，,；;、—…]+|\.+(?=\s|$))\s*', r'\s+|(?<=[\u3400-\u9fff\u3040-\u30ff0-9])'):
            for match in re.finditer(pattern, line):
                part = line[:match.end()]
                duration = _dialogue_floor_ms(part, is_split_beat=bool(chunks))
                if duration > limit:
                    break
                if duration and match.end() < len(line):
                    cut = match.end()
            if cut:
                break
        if not cut:
            break
        chunks.append(line[:cut])
        line = line[cut:]
        limit = remaining_limit
    return [*chunks, line]


def _split_visual_beats(shot: Shot, spoken: str, count: int) -> list[str]:
    """Allocate the authored action once, in order. Never move a transfer away from its recorded landing."""
    prose = (shot.shotProse or shot.actionAndLanding or shot.motionPrompt or '').strip()
    if spoken in prose:
        prose = re.sub(r'(?:[：:]\s*)?["“「]' + re.escape(spoken) + r'["”」]', '', prose).rstrip(' ，,。.')
    if not prose or shot.propTransitions:
        return [prose]
    pauses = [
        m for m in re.finditer(r'“[^”]*”|「[^」]*」|"[^"]*"|([。！？!?；;，,]|\.(?=\s))', prose)
        if m.group(1) and m.end() < len(prose)
    ]
    boundaries = [m.end() for m in pauses if m.group(1) not in '，,']
    if len(boundaries) < count - 1:
        boundaries = [m.end() for m in pauses]
    offsets = [0, *boundaries, len(prose)]
    n = min(count, len(offsets) - 1)
    cuts = [offsets[i * (len(offsets) - 1) // n] for i in range(n + 1)]
    return [prose[start:end].strip(' ，,；;') for start, end in zip(cuts, cuts[1:])]


def _split_monologue_subshot(
    shot: Shot,
    pure_spoken: str,
    *,
    max_subshot_ms: int,
    max_clip_ms: int,
    scene_id: str,
    used_numbers: set[str],
    assets_by_key: Mapping[str, DramaAssetSpec],
    is_en: bool,
    first_budget_ms: int,
) -> list[Shot]:
    chunks = split_dialogue_into_beat_chunks(
        pure_spoken, max_subshot_ms=max_subshot_ms, max_clip_ms=max_clip_ms, first_budget_ms=first_budget_ms,
    )
    if len(chunks) < 2:
        return [shot]

    dspec = shot.dialogueSpec
    speaker_key = strip_at_prefix(dspec.speakerRef) if (dspec and dspec.speakerRef) else (shot.speakerKey or '')
    delivery = dspec.deliveryMode if dspec else 'on_screen'
    in_frame, _ = resolve_shot_frame_presence(shot, shot.characterKeys, assets_by_key)
    listener_key = next(
        (k for k in in_frame if speaker_key and k != speaker_key and delivery == 'on_screen'), None,
    )
    prop_key = next(
        (strip_at_prefix(pk) for pk in shot.propKeys if strip_at_prefix(pk) in assets_by_key), None,
    )
    base_shot_key = shot.shotKey or sanitize_shot_key(shot.number, 'shot')
    visuals = _split_visual_beats(shot, pure_spoken, len(chunks))
    result: list[Shot] = []

    for idx, chunk in enumerate(chunks):
        sub_is_cont = idx > 0 or bool(dspec and dspec.isContinuation)
        chunk_dur_ms = min(max_clip_ms, _dialogue_floor_ms(chunk, is_split_beat=True))
        if idx == 0:
            sub_num = shot.number
            sub_key = shot.shotKey
        else:
            sub_num = next_patch_shot_id(tuple(used_numbers), shot.number, scene_id)
            used_numbers.add(sub_num)
            sub_key = sanitize_shot_key(f'{base_shot_key}_b{idx + 1}', f'{base_shot_key}_{idx + 1}')

        action = visuals[idx] if idx < len(visuals) else ''
        cutaway = idx == 1 and not action and (listener_key or prop_key)
        sub_delivery: DialogueDeliveryMode = 'off_screen' if cutaway and delivery == 'on_screen' else delivery
        sub_dspec = (
            dspec.model_copy(
                update={
                    'line': chunk,
                    'deliveryMode': sub_delivery,
                    'isContinuation': sub_is_cont,
                }
            )
            if dspec is not None
            else ShotDialogueSpec(
                speakerRef=ensure_at_prefix(speaker_key) if speaker_key else None,
                speakerLabel=assets_by_key[speaker_key].name if speaker_key in assets_by_key else None,
                deliveryMode=sub_delivery,
                isContinuation=sub_is_cont,
                line=chunk,
            )
        )

        updates: dict[str, Any] = {
            'number': sub_num,
            'shotKey': sub_key,
            'durationMs': chunk_dur_ms,
            'dialogue': chunk,
            'dialogueSpec': sub_dspec,
            'overlayContinueFromPrev': True if (idx > 0 and shot.overlayText) else shot.overlayContinueFromPrev,
            'clipSceneBlocking': shot.clipSceneBlocking if idx == 0 else None,
            'clipAudioDirection': shot.clipAudioDirection if idx == 0 else None,
            'cameraMove': 'Fixed' if is_en else '固定',
            'cameraMovementKind': 'static',
            'shotProse': action or None,
            'motionPrompt': action or None,
            'actionAndLanding': action or None,
        }
        if idx > 0:
            if cutaway:
                focus = ensure_at_prefix(cutaway)
                updates['subjectRefs'] = (ShotAssetStateRef(assetKey=focus),) if listener_key else ()
                updates['counterpartRefs'] = ()
            elif delivery == 'on_screen' and speaker_key in assets_by_key:
                focus = ensure_at_prefix(speaker_key)
            else:
                focus = ensure_at_prefix(shot.sceneKey) if shot.sceneKey else ('the setting' if is_en else '场景')
            preceding = framing_scale_rank(result[-1], landing=True)
            if not preceding or preceding <= 3:
                framing = 'Close-up' if is_en else '特写'
            else:
                framing = 'Wide shot' if is_en else '全景'
            opening = f'{framing} of {focus}' if is_en else f'{focus}的{framing}'
            landing = action or (shot.facingDirection if not cutaway else None)
            if not landing:
                landing = f'Focus settles on {focus}' if is_en else f'焦点落在{focus}'
            updates.update(
                beatKind=None,
                dominantSubjectKey=strip_at_prefix(focus) if focus.startswith('@') else None,
                propTransitions=(),
                shotSizeAndAngle=framing,
                shotSize=framing,
                cameraAngle=None,
                visualPrompt=opening,
                firstFrame=opening,
                motionPrompt=landing,
                actionAndLanding=landing,
                shotProse=landing,
                blockingPosition=None,
                facingDirection=None,
                soundAndEdit=None,
                soundCue=None,
            )
        updates['text'] = '\n'.join(filter(None, (updates['shotProse'], chunk)))
        result.append(shot.model_copy(update=updates))
    return result


def _fit_director_clip_durations(
    shots: tuple[Shot, ...], max_clip_ms: int, group_budgets: Mapping[str, int],
) -> tuple[Shot, ...]:
    """Fit modest overages using only slack above the speech and action floors."""
    fitted: list[Shot] = []
    for group_id, group in groupby(shots, key=lambda sh: sh.beatGroupId):
        members = list(group)
        floors = [
            max(min(sh.durationMs, 2000), _dialogue_floor_ms(
                extract_pure_spoken_text(sh.dialogueSpec, sh.dialogue),
                is_split_beat=bool(sh.dialogueSpec and (
                    sh.dialogueSpec.isContinuation or sh.dialogueSpec.deliveryMode != 'on_screen'
                    or (i + 1 < len(members) and members[i + 1].dialogueSpec
                        and members[i + 1].dialogueSpec.isContinuation)
                )),
            ))
            for i, sh in enumerate(members)
        ]
        durations = [max(sh.durationMs, floor) for sh, floor in zip(members, floors)]
        total = sum(durations)
        budget = group_budgets.get(group_id, max_clip_ms) if group_id else max_clip_ms
        over = total - min(max_clip_ms, max(budget, sum(floors)))
        slack = total - sum(floors)
        if (max_clip_ms > SINGLE_SHOT_MAX_MS and group_id and len(members) > 1
                and 0 < over <= min(slack, max_clip_ms * 0.35)):
            for i, floor in enumerate(floors):
                available = durations[i] - floor
                if not over:
                    break
                trim = round(over * available / slack)
                durations[i] -= trim
                slack -= available
                over -= trim
        fitted.extend(
            sh.model_copy(update={'durationMs': duration}) if duration != sh.durationMs else sh
            for sh, duration in zip(members, durations)
        )
    excess = sum(infer_camera_movement_kind(s) != 'static' for s in fitted) - len(fitted) // 2
    if excess > 0 and len(fitted) >= 4:
        for i, sh in enumerate(fitted):
            if sh.dialogueSpec and sh.dialogueSpec.deliveryMode == 'voiceover':
                continue
            if (sh.beatGroupId and infer_camera_movement_kind(sh) != 'static'
                    and (is_silent_reaction(sh) or extract_shot_dialogue(sh))
                    and not _PHYSICAL_ACTION.search(sh.actionAndLanding or sh.shotProse or '')):
                fixed = '固定' if re.search(r'[\u3400-\u9fff]', sh.cameraMove or '') else 'Fixed'
                fitted[i] = sh.model_copy(update={'cameraMove': fixed, 'cameraMovementKind': 'static'})
                excess -= 1
                if not excess:
                    break
    return tuple(fitted)


def _bind_reaction_to_turn(shots: list[Shot], turn: Shot, segment_id: str | None) -> Shot:
    """Move a detached preparation to the head of its turn. Headers belong to a whole group."""
    prep = shots[-1]
    if turn.beatGroupId and prep.beatGroupId == turn.beatGroupId:
        return turn
    if prep.beatGroupId:
        for i in range(len(shots) - 2, -1, -1):
            prior = shots[i]
            if prior.beatGroupId != prep.beatGroupId or (segment_id and prior.segmentId != segment_id):
                break
            if prior.clipSceneBlocking or prior.clipAudioDirection:
                shots[i] = prior.model_copy(update={'clipSceneBlocking': None, 'clipAudioDirection': None})
    group = turn.beatGroupId or f'turn-{turn.shotKey or turn.number}'[:80]
    shots[-1] = prep.model_copy(update={
        'beatGroupId': group,
        'clipSceneBlocking': turn.clipSceneBlocking,
        'clipAudioDirection': turn.clipAudioDirection,
    })
    return turn.model_copy(update={'beatGroupId': group, 'clipSceneBlocking': None, 'clipAudioDirection': None})


_LEADING_SIZE = re.compile(
    r'^(?:大?特写|中?近景|中?全景|全身景|中景|大?远景|(?:medium |extreme )?close[- ]?up\b|'
    r'(?:medium wide|medium|full|wide|establishing) shot\b|(?:mcu|ecu|cu|ms|mls|ews|ws)\b)', re.I,
)


def _reframe_forced_cuts(plan: Storyboard, *, is_en: bool, segment_id: str | None) -> Storyboard:
    """Adjust conflicting boundaries only. Preserve authored angles inside clips."""
    from .drama_clip_planner import VideoCapabilityProfile, cross_clip_cut_defect, plan_capability_clips

    min_ms, max_ms = storyboard_clip_bounds_ms(plan)
    if max_ms <= SINGLE_SHOT_MAX_MS:
        return plan
    refs = plan.style.maxReferenceImages if plan.style else None
    caps = VideoCapabilityProfile(
        minDurationMs=min_ms, maxDurationMs=max_ms,
        maxReferenceImages=plan.l1Constitution.maxReferenceImages if refs is None and plan.l1Constitution else refs,
    )
    cuts: set[int] = set()
    total = 0
    for clip in plan_capability_clips(plan, caps):
        cuts.add(total)
        total += len(clip.shots)
    scenes: list[Scene] = []
    offset = 0
    for scene in plan.scenes:
        shots = list(scene.shots)
        for i, sh in enumerate(shots):
            if not i or (segment_id and sh.segmentId != segment_id):
                continue
            prev = shots[i - 1]
            if not static_opening_frame(sh.firstFrame or sh.visualPrompt, sh.shotProse):
                continue
            if offset + i not in cuts or cross_clip_cut_defect(prev, sh) != 'l5_cross_clip_jump_cut':
                continue
            left = framing_scale_rank(prev, landing=True)
            if left == 4:
                size = 'Full shot' if is_en else '中全景'
            elif left in (2, 3):
                size = 'Close-up' if is_en else '特写'
            else:
                size = 'Medium shot' if is_en else '中景'
            framing = sh.shotSizeAndAngle or sh.shotSize or ''
            suffix = _LEADING_SIZE.sub('', framing).strip() if _LEADING_SIZE.match(framing) else ''
            angle = suffix.lstrip('·・,， ').strip() or sh.cameraAngle
            fields = {
                'shotSize': size,
                'cameraAngle': angle,
                'shotSizeAndAngle': size + suffix if suffix else (f'{size}·{angle}' if angle else size),
            }
            for name in ('visualPrompt', 'firstFrame', 'shotProse', 'actionAndLanding', 'motionPrompt'):
                value = getattr(sh, name)
                if value and _LEADING_SIZE.match(value):
                    fields[name] = _LEADING_SIZE.sub(size, value)
            shots[i] = sh.model_copy(update=fields)
        offset += len(shots)
        scenes.append(scene.model_copy(update={'shots': tuple(shots)}))
    return plan.model_copy(update={'scenes': tuple(scenes)})


def auto_optimize_storyboard_timing(
    plan: Storyboard,
    *,
    max_clip_duration_ms: int | None = None,
    adapt_target_to_natural_floor: bool = False,
    max_dialogue_subshot_ms: int = 6500,
    enforce_limits_only: bool = False,
    segment_id: str | None = None,
) -> tuple[Storyboard, dict]:
    """Keep short lines intact when they fit the model, splitting longer speech at natural boundaries."""
    from .drama_clip_planner import has_temporal_or_continuity_jump

    style = plan.style or DramaStyleSpec(stylePreset='none')
    l1 = plan.l1Constitution
    min_ms, max_ms = storyboard_clip_bounds_ms(plan)
    eff_max_clip_ms = max(2000, min(60000, max_clip_duration_ms or max_ms))
    eff_subshot_cap_ms = min(eff_max_clip_ms, max(4500, int(max_dialogue_subshot_ms)))
    is_en = infer_drama_locale(plan.title, plan.overview) == 'en-US'
    assets_by_key = {a.key: a for a in plan.assets}
    used_numbers = {sh.number for sc in plan.scenes for sh in sc.shots}

    lengthened_count = 0
    split_shot_count = 0
    created_subshot_count = 0
    tightened_count = 0
    saved_slack_ms = 0
    split_map: dict[tuple[str, str | None, str], list[str]] = {}

    next_scenes_pass1: list[Scene] = []
    for sc_idx, scene in enumerate(plan.scenes, 1):
        sc_id = scene.sceneId or f'{plan.episodeId}-{sc_idx}'
        group_budgets = {
            key: sum(sh.durationMs for sh in group)
            for key, group in groupby(scene.shots, key=lambda sh: sh.beatGroupId) if key
        }
        new_shots: list[Shot] = []
        for index, shot in enumerate(scene.shots):
            if segment_id is not None and shot.segmentId != segment_id:
                new_shots.append(shot)
                continue
            pure_spoken = (
                shot.dialogueSpec.line
                if (shot.dialogueSpec is not None and shot.dialogueSpec.line and shot.dialogueSpec.line.strip())
                else extract_shot_dialogue(shot)
            )
            lead_in = bool(
                eff_max_clip_ms > SINGLE_SHOT_MAX_MS and new_shots
                and (segment_id is None or new_shots[-1].segmentId == segment_id)
                and is_reaction_lead_in(new_shots[-1], shot)
                and not has_temporal_or_continuity_jump(new_shots[-1], shot)
            )
            if lead_in:
                if shot.beatGroupId and shot.beatGroupId != new_shots[-1].beatGroupId:
                    group_budgets.pop(shot.beatGroupId, None)
                shot = _bind_reaction_to_turn(new_shots, shot, segment_id)
            first_budget_ms = eff_max_clip_ms - (new_shots[-1].durationMs if lead_in else 0)
            if not pure_spoken:
                following = scene.shots[index + 1] if index + 1 < len(scene.shots) else None
                if following and (has_temporal_or_continuity_jump(shot, following)
                                  or (segment_id and following.segmentId != segment_id)):
                    following = None
                fitted = fit_silent_reaction(shot, following, max_clip_ms=eff_max_clip_ms)
                if fitted.durationMs < shot.durationMs:
                    saved_slack_ms += shot.durationMs - fitted.durationMs
                    tightened_count += 1
                elif fitted.durationMs > shot.durationMs:
                    lengthened_count += 1
                shot = fitted
                if (enforce_limits_only or lead_in) and shot.durationMs > first_budget_ms:
                    shot = shot.model_copy(update={'durationMs': first_budget_ms})
                new_shots.append(shot)
                continue

            is_cont_or_os = bool(
                shot.dialogueSpec is not None
                and (shot.dialogueSpec.isContinuation or shot.dialogueSpec.deliveryMode != 'on_screen')
            )
            cjk_cnt, en_cnt = count_spoken_units(pure_spoken)
            is_single_breath = cjk_cnt <= 32 and en_cnt <= 20
            req_ms = _dialogue_floor_ms(pure_spoken, is_split_beat=bool(shot.dialogueSpec and shot.dialogueSpec.isContinuation))

            if lead_in and req_ms <= first_budget_ms < shot.durationMs:
                saved_slack_ms += shot.durationMs - first_budget_ms
                tightened_count += 1
                shot = shot.model_copy(update={'durationMs': first_budget_ms})
            multi_sentence = bool(re.search(r'[。！？!?；;]\s*[^。！？!?；;\s]|\.\s+\w', pure_spoken))
            split_for_pacing = (not is_single_breath or (multi_sentence and req_ms >= 8000)) and req_ms > eff_subshot_cap_ms
            if req_ms > first_budget_ms or split_for_pacing:
                split_beats = _split_monologue_subshot(
                    shot,
                    pure_spoken,
                    max_subshot_ms=min(eff_max_clip_ms, 7500) if enforce_limits_only and lead_in else eff_subshot_cap_ms,
                    max_clip_ms=eff_max_clip_ms,
                    first_budget_ms=first_budget_ms,
                    scene_id=sc_id,
                    used_numbers=used_numbers,
                    assets_by_key=assets_by_key,
                    is_en=is_en,
                )
                if len(split_beats) > 1:
                    split_shot_count += 1
                    created_subshot_count += len(split_beats) - 1
                    split_map[sc_id, shot.segmentId, shot.number] = [b.number for b in split_beats]
                    new_shots.extend(split_beats)
                    continue

            if enforce_limits_only:
                duration = min(shot.durationMs, eff_max_clip_ms)
                if duration >= (8000 if multi_sentence else 12000) and duration - req_ms >= 500:
                    duration = req_ms
                new_shots.append(shot.model_copy(update={'durationMs': duration}) if duration != shot.durationMs else shot)
                continue

            speech_ms = int(math.ceil(estimate_dialogue_duration_ms(pure_spoken) / 500) * 500)
            tight_ms = max(speech_ms, _dialogue_tighten_target_ms(pure_spoken, is_split_beat=is_cont_or_os))
            if shot.durationMs > tight_ms and (
                (shot.durationMs - tight_ms >= 1500 and shot.durationMs >= 6500)
                or (shot.durationMs > eff_subshot_cap_ms and shot.durationMs - tight_ms >= 500)
            ):
                saved_slack_ms += shot.durationMs - tight_ms
                tightened_count += 1
                new_shots.append(shot.model_copy(update={'durationMs': min(eff_max_clip_ms, tight_ms)}))
                continue

            crisp_min_ms = max(2500, speech_ms)
            if is_single_breath and shot.durationMs >= crisp_min_ms and shot.durationMs <= eff_max_clip_ms:
                new_shots.append(shot)
                continue

            if req_ms <= shot.durationMs and shot.durationMs <= eff_max_clip_ms:
                new_shots.append(shot)
                continue

            clamped_ms = min(eff_max_clip_ms, max(shot.durationMs, req_ms))
            if clamped_ms != shot.durationMs:
                lengthened_count += 1
                new_shots.append(shot.model_copy(update={'durationMs': clamped_ms}))
            else:
                new_shots.append(shot)

        timed_shots = tuple(new_shots)
        if enforce_limits_only or group_budgets:
            timed_shots = tuple(
                sh
                for affected, group in groupby(new_shots, key=lambda sh: segment_id is None or sh.segmentId == segment_id)
                for sh in (_fit_director_clip_durations(tuple(group), eff_max_clip_ms, group_budgets) if affected else group)
            )
        next_scenes_pass1.append(scene.model_copy(update={'shots': timed_shots}))

    target_sec = (
        style.targetEpisodeDurationSec
        if style.targetEpisodeDurationSec is not None
        else (l1.targetEpisodeDurationSec if l1 is not None else 90)
    )
    total_after_pass1_ms = sum(sh.durationMs for sc in next_scenes_pass1 for sh in sc.shots)

    next_scenes_pass2: list[Scene] = []
    if not enforce_limits_only and target_sec and target_sec > 0 and total_after_pass1_ms > target_sec * 1000:
        for sc in next_scenes_pass1:
            sc_shots: list[Shot] = []
            for sh in sc.shots:
                pure_sp = (
                    sh.dialogueSpec.line.strip()
                    if (sh.dialogueSpec is not None and sh.dialogueSpec.line and sh.dialogueSpec.line.strip())
                    else extract_shot_dialogue(sh)
                )
                floor_ms = _dialogue_floor_ms(pure_sp) if pure_sp else 2500
                if sh.durationMs - floor_ms >= 1500:
                    saved_slack_ms += sh.durationMs - floor_ms
                    tightened_count += 1
                    sc_shots.append(sh.model_copy(update={'durationMs': floor_ms}))
                else:
                    sc_shots.append(sh)
            next_scenes_pass2.append(sc.model_copy(update={'shots': tuple(sc_shots)}))
    else:
        next_scenes_pass2 = next_scenes_pass1

    next_l3_segments = plan.l3Segments
    if split_map and plan.l3Segments:
        rebuilt_l3: list[L3Segment] = []
        for seg in plan.l3Segments:
            expanded_ids: list[str] = []
            for sid in seg.shotIds:
                split = split_map.get((seg.sceneId, seg.id, sid)) or split_map.get((seg.sceneId, None, sid))
                expanded_ids.extend(split or [sid])
            rebuilt_l3.append(seg.model_copy(update={'shotIds': tuple(expanded_ids)}))
        next_l3_segments = tuple(rebuilt_l3)

    final_total_ms = sum(sh.durationMs for sc in next_scenes_pass2 for sh in sc.shots)
    final_total_sec = round(final_total_ms / 1000.0, 1)
    adapted_to_natural = False
    eff_max_clip_sec = eff_max_clip_ms // 1000
    min_ms = min(min_ms, eff_max_clip_ms)
    next_style = style.model_copy(update={'maxClipDurationMs': eff_max_clip_ms, 'minClipDurationMs': min_ms})
    if adapt_target_to_natural_floor and target_sec and target_sec > 0 and final_total_sec > target_sec * 1.2:
        adapted_to_natural = True
        next_style = next_style.model_copy(update={'targetEpisodeDurationSec': 0})

    next_l1 = l1
    if l1 and (adapted_to_natural or eff_max_clip_sec != l1.maxClipDurationSec or min_ms // 1000 != l1.minClipDurationSec
               or (style.maxReferenceImages is not None and style.maxReferenceImages != l1.maxReferenceImages)):
        next_l1 = build_l1_constitution(
            aspect_ratio=l1.aspectRatio,
            style_preset=style.stylePreset,
            style_prompt=style.stylePrompt,
            min_clip_sec=min_ms // 1000,
            max_clip_sec=eff_max_clip_sec,
            max_reference_images=style.maxReferenceImages if style.maxReferenceImages is not None else l1.maxReferenceImages,
            target_episode_duration_sec=0 if adapted_to_natural else l1.targetEpisodeDurationSec,
            locale=infer_drama_locale(plan.title, plan.overview),
        ).model_copy(update={'visualMotifPolarity': l1.visualMotifPolarity})

    updated_plan = with_derived_timecodes(
        plan.model_copy(
            update={
                'scenes': tuple(next_scenes_pass2),
                'style': next_style,
                'l1Constitution': next_l1,
                'l3Segments': next_l3_segments,
            }
        )
    )
    updated_plan = _reframe_forced_cuts(updated_plan, is_en=is_en, segment_id=segment_id)
    summary = dict(
        lengthenedCount=lengthened_count,
        splitShotCount=split_shot_count,
        createdSubshotCount=created_subshot_count,
        tightenedCount=tightened_count,
        savedSlackSec=round(saved_slack_ms / 1000.0, 1),
        adaptedToNaturalDuration=adapted_to_natural,
        maxClipDurationMs=eff_max_clip_ms,
        totalDurationMs=final_total_ms,
        formattedDuration=format_mm_ss(final_total_ms),
    )
    return updated_plan, summary
