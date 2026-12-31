"""Three-stage LLM short-drama director breakdown and deterministic verification harness.

Stage 1: Deterministic source segmentation and citation anchoring (seg_001..seg_NNN).
Stage 2: Short-drama director system & task prompt (visual continuity locks, beat cutting,
         strict static-start-frame vs motion separation, and verbatim dialogue preservation).
Stage 3: Five-point deterministic verification and single-round auto-repair loop.
"""
import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable, Iterable, Sequence
from dataclasses import dataclass
import json
import logging
import math
from pathlib import Path
import re
import time
from typing import Any, Literal
from uuid import UUID

import httpx

from opendirector.domain.creation.contract_messages import contract_message, contract_text
from opendirector.domain.creation.drama_continuity import PropTransition, scope_directed_openings
from opendirector.domain.creation.drama_l1_l5 import (
    ForeshadowingTag,
    L3_FORBIDDEN_CAMERA_TERMS,
    L3FunctionKind,
    L3Segment,
    ShotAssetStateRef,
    ShotDialogueSpec,
    build_cjk_safe_at_token_pattern,
    build_l1_constitution,
    clean_visual_entity_name,
    count_spoken_units,
    ensure_at_prefix,
    filter_structural_registry_props,
    next_patch_shot_id,
    parse_entity_token,
    run_l5_gate_checklist,
    sanitize_visual_state_snapshot,
    scan_at_entity_keys,
    strip_at_prefix,
    strip_leading_speaker_prefix,
)
from .drama_rule_draft_parser import _slug_key, script_header
from .drama_director_skill import (
    continuity_rules,
    build_skill_l2_l3_messages,
    build_skill_scene_repair_messages,
    build_skill_single_pass_messages,
    build_skill_whole_scene_messages,
)
from .drama_stream_scanner import (
    IncrementalStoryboardStreamScanner,
    _OPEN_FENCE_PREFIX_RE,
    _extract_array_objects,
    _flatten_clip_objects_to_shots,
    _scan_batch_shots_stream,
    _scan_object_fields,
    _shot_dict_to_preview,
    parse_stream_duration_ms,
)
from opendirector.domain.creation.drama_diagnostics import (
    dialogue_defects,
    storyboard_dialogue_defects,
    uncovered_beats,
)
from opendirector.domain.creation.drama_script import (
    is_silent_reaction,
    static_opening_frame,
    storyboard_clip_bounds_ms,
)
from opendirector.domain.creation.drama_registry import (
    DRAMA_CREATION_COPY,
    DramaAssetSpec,
    DramaLocale,
    DramaStyleSpec,
    StoryboardParseMode,
    infer_drama_locale,
    normalize_drama_locale,
)
from opendirector.domain.creation.drama_script import (
    Citation,
    ExpectedSpokenLineSpec,
    Scene,
    Shot,
    Storyboard,
    StoryboardBreakdownMeta,
    auto_optimize_storyboard_timing,
    check_storyboard_dialogue_timing,
    effective_shot_key,
    estimate_dialogue_duration_ms,
    storyboard_error,
    with_derived_timecodes,
)
from opendirector.domain.generation import GenerationError
from opendirector.domain.projects import ProjectError
from opendirector.domain.providers import bailian
from opendirector.domain.providers.capabilities import ChatRequest
from opendirector.integrations.chat_completions import (
    chat_payload,
    structured_output_max_tokens,
)
from opendirector.integrations.generation_errors import (
    checked,
    provider_failure,
    transport_failure,
)
from opendirector.integrations.http_settings import MODEL_HTTP_HOOKS, trust_environment
from opendirector.integrations.model_adapters import (
    deepseek_flash_chat,
    official_minimax_flash_chat,
)
from opendirector.ports.gateway import gateway

logger = logging.getLogger(__name__)

_SCENE_HEADING_RE = re.compile(
    r'^(?:#{1,3}\s*)?(?:(?:第\s*[0-9一二三四五六七八九十百]+\s*场|场\s*[0-9一二三四五六七八九十百]+|场次\s*[0-9一二三四五六七八九十百]+|'
    r'Scene\s+\d+|(?:INT|EXT|INT\./EXT)\.\s+))(.*)$',
    re.IGNORECASE,
)
_CAST_LINE_RE = re.compile(r'^(?:出场|人物|角色|出场人物|演员|Cast|Characters)\s*[:：]\s*(.*)$', re.IGNORECASE)
_PROP_LINE_RE = re.compile(r'^(?:道具|关键道具|物件|Props?)\s*[:：]\s*(.*)$', re.IGNORECASE)
_SHOT_HEADER_RE = re.compile(
    r'^(?:#{2,4}\s*)?(?:镜头|镜号|镜|第\s*([0-9]+)\s*镜|Shot|SHOT)\s*([0-9A-Za-z_-]+)?(?:\s*[·\-—:：|(（]\s*(.*))?$'
)
_DURATION_TOKEN_RE = re.compile(r'(\d+(?:\.\d+)?)\s*(?:秒|s|sec|seconds?)\b', re.IGNORECASE)
_SOUND_SOURCE_RE = re.compile(
    r'^(?:音效|声音|环境音|配乐|背景音|音乐|广播|系统提示|旁白字幕|画外字幕|字幕|花字|屏幕文字|特效字幕|'
    r'出场人物|出场|人物|角色|演员|人物小传|角色设定|内景|外景|时间|地点|'
    r'画面|景别|动作|机位|运镜|备注|场次|场景|道具|关键道具|时长|'
    r'大特写|特写|近景|中近景|中景|中远景|全景|远景|大远景|空镜|主观镜头|主观视角|俯拍|仰拍|平视|推镜|拉镜|摇镜|移镜|跟拍|'
    r'SFX|Sound|Audio|BGM|Music|Caption|Subtitle|Subtitles|Super|Cast|Characters|Time|Location|Props?|Note|Action|Camera|Shot|Visual|Duration|'
    r'Close-up|Close up|Extreme close-up|Medium shot|Wide shot|Establishing shot|CU|ECU|MCU|MS|MLS|WS|EWS|POV)$',
    re.IGNORECASE,
)
_DIALOGUE_LINE_RE = re.compile(
    r'^([^:：（()）【\[<>#*\x60]{1,24}?)(\s*[（(][^()（）]{1,40}[）)])?\s*[:：]\s*(.+)$'
)
_CHAR_BIO_HEADER_RE = re.compile(r'^(?:人物|角色|人物小传|角色设定|Characters|Cast)\s*[:：]?\s*$', re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r'```(?:json)?\s*(.*?)\s*```', re.DOTALL | re.IGNORECASE)
_THINK_BLOCK_RE = re.compile(r'<think>.*?</think>', re.DOTALL | re.IGNORECASE)


class HarnessValidationError(ValueError):
    """Structured validation failures returned by Stage 3 to drive single-round LLM repair."""

    def __init__(self, issues: list[str]):
        self.issues = issues
        super().__init__('; '.join(issues))


SegmentKind = Literal['title', 'meta', 'scene_heading', 'shot_header', 'shot_row', 'sound_cue', 'dialogue', 'action']


@dataclass(frozen=True)
class SourceSegment:
    segment_id: str
    asset_id: UUID
    locator: str
    kind: SegmentKind
    text: str
    shot_number_hint: str | None = None
    explicit_duration_ms: int | None = None
    speaker_hint: str | None = None
    dialogue_hint: str | None = None


@dataclass(frozen=True)
class ExpectedShotRow:
    segment_id: str
    number: str
    scene_title: str
    explicit_duration_ms: int | None
    dialogue: str | None


@dataclass(frozen=True)
class ExpectedDialogue:
    segment_id: str
    speaker: str | None
    text: str


@dataclass(frozen=True)
class AnchoredScriptPlan:
    content_locale: DramaLocale
    inferred_title: str | None
    stem_title: str
    input_mode: Literal['structured_shot_list', 'narrative_screenplay']
    segments: tuple[SourceSegment, ...]
    segment_map: dict[str, SourceSegment]
    character_hints: OrderedDict[str, str]
    prop_hints: OrderedDict[str, str]
    expected_shot_rows: tuple[ExpectedShotRow, ...]
    expected_scene_headings: tuple[str, ...]
    expected_dialogues: tuple[ExpectedDialogue, ...]


def _slug_asset_key(prefix: str, index: int, raw: str) -> str:
    cleaned = re.sub(r'[^A-Za-z0-9_\u4e00-\u9fff]+', '_', (raw or '').strip()).strip('_')
    suffix = cleaned[:24] if cleaned else f'{index:02d}'
    return f'{prefix}_{index:02d}_{suffix}'


def _strip_parenthetical_annotations(raw: str | None) -> str:
    if not raw:
        return ''
    cur = raw
    prev = None
    while cur != prev:
        prev = cur
        cur = re.sub(r'[（(【\[][^()（）【\[\]】]*[）)】\]]', '', cur)
    cur = re.sub(r'[（(【\[][^()（）【\[\]】]*$', '', cur)
    cur = re.sub(r'^[^()（）【\[\]】]*[）)】\]]', '', cur)
    return cur.strip()


def _normalize_name(name: str | None) -> str:
    if not name:
        return ''
    stripped = _strip_parenthetical_annotations(name)
    return re.sub(r'[\s_\-·・]+', '', stripped).casefold()


def _unify_character_hints(raw_hints: OrderedDict[str, str]) -> OrderedDict[str, str]:
    """Deduplicate speaker hints with parenthetical delivery notes and short given-name aliases (`A` <-> `A·B`)."""
    cleaned_map: OrderedDict[str, str] = OrderedDict()
    for raw_key, bio in raw_hints.items():
        clean_k = _strip_parenthetical_annotations(raw_key).strip(" '\"\t:：")
        if not clean_k or len(clean_k) > 32 or _SOUND_SOURCE_RE.match(clean_k):
            continue
        if clean_k not in cleaned_map:
            cleaned_map[clean_k] = bio
        elif bio and not cleaned_map[clean_k]:
            cleaned_map[clean_k] = bio

    dot_full_names = [k for k in cleaned_map if ('·' in k or '・' in k)]
    unified: OrderedDict[str, str] = OrderedDict()
    for name_k, bio in cleaned_map.items():
        target_k = name_k
        if '·' not in name_k and '・' not in name_k and len(name_k) >= 2:
            matches = [
                fn for fn in dot_full_names
                if re.split(r'[·・]', fn, maxsplit=1)[0].strip() == name_k
            ]
            if len(matches) == 1:
                target_k = matches[0]
        if target_k == name_k:
            bare_cur = target_k.rstrip('们')
            for existing_u in unified:
                bare_ex = existing_u.rstrip('们')
                if (
                    len(bare_cur) >= 2
                    and len(bare_ex) >= 2
                    and (
                        bare_cur == bare_ex
                        or (
                            (bare_cur.endswith(bare_ex) or bare_ex.endswith(bare_cur))
                            and re.match(r'^[\d一二三四五六七八九十百两几多群众]+', bare_cur if len(bare_cur) > len(bare_ex) else bare_ex)
                        )
                    )
                ):
                    target_k = existing_u
                    break
        if target_k not in unified:
            unified[target_k] = bio
        elif bio and not unified[target_k]:
            unified[target_k] = bio
    return unified


def _expand_raw_l2_asset_items(raw_assets: Iterable[Any]) -> list[dict[str, Any]]:
    """Split slash-merged pseudo-character cards (e.g. `RoleA/RoleB`) into distinct single-role L2 character cards."""
    expanded: list[dict[str, Any]] = []
    for item in raw_assets:
        if not isinstance(item, dict):
            expanded.append(item)
            continue
        item = DramaAssetSpec.normalize_state_inputs(item)
        kind_raw = str(item.get('kind') or '').strip().lower()
        name_raw = str(item.get('name') or '').strip()
        if kind_raw == 'character' and ('/' in name_raw or '／' in name_raw):
            parts = [
                _strip_parenthetical_annotations(p).strip()
                for p in re.split(r'[/／]+', name_raw)
            ]
            valid_parts = [p for p in parts if p and not _SOUND_SOURCE_RE.match(p)]
            if len(valid_parts) >= 2:
                base_key = str(item.get('key') or 'char_split').strip() or 'char_split'
                for p_idx, part_name in enumerate(valid_parts):
                    cloned = dict(item)
                    cloned['name'] = part_name
                    cloned['key'] = base_key if p_idx == 0 else f'{base_key}_{chr(97 + min(25, p_idx))}'
                    expanded.append(cloned)
                continue
        expanded.append(item)
    return expanded


_FIRST_FRAME_ALIAS_KEYS: tuple[str, ...] = (
    'visual',
    'startFrame',
    'openingFrame',
    'frame0',
    'imagePrompt',
    'visualDescription',
    'visualPrompt',
    'first_frame',
    'start_frame',
)
_ACTION_LANDING_ALIAS_KEYS: tuple[str, ...] = (
    'action',
    'motion',
    'movement',
    'motionDescription',
    'motionPrompt',
    'action_and_landing',
)


def _shot_framing(raw: Any) -> tuple[str | None, str | None, str | None]:
    framing = str(raw or '').strip()
    if not framing:
        return None, None, None
    size, _, angle = framing.replace('・', '·').partition('·')
    size, angle = size.strip(), angle.strip()
    return framing, size if 0 < len(size) <= 80 else None, angle if 0 < len(angle) <= 160 else None


def _prop_moves(raw: dict[str, Any]) -> list[PropTransition]:
    moves = raw.get('propTransitions', ())
    if not isinstance(moves, (tuple, list)):
        raise HarnessValidationError(['propTransitions must be an array of object moves.'])
    try:
        return [PropTransition.model_validate(move) for move in moves]
    except ValueError as exc:
        raise HarnessValidationError([f'Invalid propTransitions entry: {exc}']) from exc


def _direct_shot_fields(raw: dict[str, Any], resolve_key: Callable[[str], str | None]) -> dict[str, Any]:
    def registered(token: Any) -> str | None:
        key = str(token or '').strip()
        if not key:
            return None
        resolved = resolve_key(key)
        return f'@{resolved}' if resolved else key

    return {
        'beatKind': raw.get('beatKind') or None,
        'dominantSubjectKey': registered(raw.get('dominantSubjectKey')),
        'propTransitions': [
            {**move.model_dump(), 'assetKey': registered(move.assetKey), 'holderRef': registered(move.holderRef)}
            for move in _prop_moves(raw)
        ],
        'beatGroupId': str(raw.get('beatGroupId') or '').strip()[:80] or None,
        'blockingPosition': str(raw.get('blockingPosition') or '').strip()[:400] or None,
        'facingDirection': str(raw.get('facingDirection') or '').strip()[:300] or None,
        'shotProse': str(raw.get('shotProse') or '').strip()[:10000] or None,
        'clipSceneBlocking': str(raw.get('clipSceneBlocking') or raw.get('sceneBlocking') or '').strip()[:10000] or None,
        'clipAudioDirection': str(raw.get('clipAudioDirection') or raw.get('audioDirection') or '').strip()[:4000] or None,
    }


def _normalize_raw_shot_aliases(raw_sh: dict[str, Any]) -> dict[str, Any]:
    """Map standard LLM JSON field-name aliases onto `firstFrame` / `actionAndLanding` without cross-field fabrication."""
    out = dict(raw_sh)
    ff_cur = str(out.get('firstFrame') or '').strip()
    if not ff_cur:
        for ak in _FIRST_FRAME_ALIAS_KEYS:
            cand = str(out.get(ak) or '').strip()
            if cand and cand.lower() not in {'null', 'none'}:
                out['firstFrame'] = cand
                break
    act_cur = str(out.get('actionAndLanding') or '').strip()
    if not act_cur:
        for ak in _ACTION_LANDING_ALIAS_KEYS:
            cand = str(out.get(ak) or '').strip()
            if cand and cand.lower() not in {'null', 'none'}:
                out['actionAndLanding'] = cand
                break
    if not out.get('dialogueSpec') and not out.get('dialogue'):
        for dk in ('spokenLine', 'speech', 'line'):
            d_cand = str(out.get(dk) or '').strip()
            if d_cand and d_cand.lower() not in {'null', 'none', '无'}:
                out['dialogue'] = d_cand
                break
    if not out.get('overlayText'):
        for ok in ('screenText', 'superText', 'captionText'):
            o_cand = str(out.get(ok) or '').strip()
            if o_cand and o_cand.lower() not in {'null', 'none', '无'}:
                out['overlayText'] = o_cand
                break
    return out


def _localize_harness_issue(msg: str, locale: str) -> str:
    """Translate internal validation or transport reason strings into natural `zh-CN` or `en-US`."""
    cleaned = (msg or '').strip()
    if not cleaned:
        return '拆镜结果校验未通过' if locale == 'zh-CN' else 'Storyboard verification failed'
    if locale != 'zh-CN':
        if not re.search(r'[\u4e00-\u9fff]', cleaned):
            return cleaned
        if '提交结果不明' in cleaned:
            return 'The model request ended with an unknown submission state; check the provider before retrying.'
        if '鉴权失败' in cleaned:
            return 'Model authentication failed; check the configured API key.'
        if '拒绝了访问请求' in cleaned:
            return 'Model service denied access; check API key permissions and service security policy.'
        if '拒绝了输入内容或参数' in cleaned or '参考素材' in cleaned:
            return 'Model service rejected the input or parameters.'
        if '余额' in cleaned or '额度不足' in cleaned:
            return 'Insufficient model account quota or balance.'
        if '繁忙' in cleaned or '受限' in cleaned:
            return 'Model service is rate-limited or busy; retry shortly.'
        if '暂时不可用' in cleaned:
            return 'Model service is temporarily unavailable.'
        if '敏感信息' in cleaned or '安全规则' in cleaned or '拒绝' in cleaned:
            return 'Model provider rejected the request or blocked content under safety rules.'
        return 'Upstream language model request failed.'

    if cleaned == 'Empty LLM output; expected a JSON object.' or 'returned empty output' in cleaned:
        return '模型返回内容为空，未生成有效的分镜 JSON'
    if 'Output is not valid JSON' in cleaned or 'Malformed JSON syntax' in cleaned or 'Top-level JSON value must be an object' in cleaned:
        return '模型返回格式不是合法的分镜 JSON 对象'
    if '`scenes` must be a non-empty array' in cleaned or 'No valid scenes/shots remained' in cleaned:
        return '模型未返回任何有效的场次与分镜列表'
    if '`assets` must be an array' in cleaned:
        return '模型返回的资产设定清单格式无效'
    m_ff = re.search(r"Shot '([^']+)' is missing a non-empty `?firstFrame`? or `?visualPrompt`?", cleaned)
    if m_ff:
        return f'镜头 {m_ff.group(1)} 缺少起始静帧画面'
    m_act = re.search(r"Shot '([^']+)' is missing a non-empty `?actionAndLanding`?", cleaned)
    if m_act:
        return f'镜头 {m_act.group(1)} 缺少动作与落点描述'
    if 'Source beats missing or out of order' in cleaned:
        return '原文动作或对白节拍有遗漏或顺序有误，请按剧本顺序核对分镜。'
    if 'Script dialogue coverage failed' in cleaned:
        tail = cleaned.partition(':')[2].strip()
        tail_human = re.sub(r'\bseg_\d{2,4}\s*', '', tail).strip()
        return f'部分剧本台词未覆盖或有改动：{tail_human[:160]}' if tail_human else '部分剧本台词在分镜中未覆盖或有改动'
    m_undef = re.search(r"Shot '([^']+)' references undefined (\w+) key '([^']+)'", cleaned)
    if m_undef:
        kind_zh = {'character': '角色', 'scene': '场景', 'prop': '道具'}.get(m_undef.group(2), '资产')
        return f'镜头 {m_undef.group(1)} 引用了未登记的{kind_zh}「{m_undef.group(3)}」'
    m_seg = re.search(r"Shot '([^']+)' (?:cited unknown/hallucinated `?segmentIds`?|must supply non-empty `?segmentIds`?|resolved zero valid source citations)", cleaned)
    if m_seg:
        return f'镜头 {m_seg.group(1)} 缺少有效的剧本段落归属'
    if 'Duplicate effective shotKey' in cleaned:
        return '分镜方案中存在重复的镜头编号'
    for code in (
        'chat_thinking_length_limit',
        'chat_content_filtered',
        'chat_stream_incomplete',
        'chat_stream_invalid_payload',
    ):
        translated = contract_message(code, 'zh-CN', cleaned)
        if translated:
            return translated
    if 'timeout' in cleaned.lower():
        return '上游语言模型请求超时'
    if 'socket' in cleaned.lower() or 'connection' in cleaned.lower() or 'connect' in cleaned.lower():
        return '上游语言模型连接中断'
    if re.search(r'[\u4e00-\u9fff]', cleaned):
        return cleaned
    return f'模型输出未通过结构核验（{cleaned[:120]}）'


def _next_stream_scan_stride(last_scan_chars: int) -> int:
    return max(48, last_scan_chars // 4 if last_scan_chars < 600 else last_scan_chars // 3)


def _localize_harness_reason(issues_or_msg: Sequence[str] | str, locale: str) -> str:
    if isinstance(issues_or_msg, str):
        parts = [p.strip() for p in issues_or_msg.split(';') if p.strip()] or [issues_or_msg]
    else:
        parts = [str(p).strip() for p in issues_or_msg if str(p).strip()]
    localized = [_localize_harness_issue(p, locale) for p in parts[:4]]
    sep = '；' if locale == 'zh-CN' else '; '
    return sep.join(localized)[:240]


def _storyboard_llm_failed_error(
    model_name: str,
    reason: str,
    *,
    ui_loc: str,
    status: int,
    default_reason_en: str = 'request failed',
    default_reason_zh: str = '请求失败',
) -> ProjectError:
    clean_reason = (reason or '').strip()[:240] or (default_reason_zh if ui_loc == 'zh-CN' else default_reason_en)
    if ui_loc == 'zh-CN':
        msg = contract_message(
            'storyboard_llm_failed',
            'zh-CN',
            '',
            fields={'model': model_name, 'reason': clean_reason},
        )
    else:
        msg = contract_text('storyboard_llm_failed', model=model_name, reason=clean_reason)
    return ProjectError(
        msg or contract_text('storyboard_llm_failed', model=model_name, reason=clean_reason),
        status,
        code='storyboard_llm_failed',
    )


def _raise_or_wrap_llm_failure(
    exc: Exception,
    *,
    model_name: str,
    reason: str,
    ui_loc: str,
    default_status: int,
) -> None:
    if (
        isinstance(exc, ProjectError)
        and not isinstance(exc, GenerationError)
        and bool(exc.code and exc.code.startswith(('storyboard_', 'chat_')))
    ):
        if ui_loc == 'zh-CN':
            zh_msg = contract_message(exc.code, 'zh-CN', str(exc))
            if zh_msg:
                raise ProjectError(zh_msg, exc.status, code=exc.code) from exc
        raise exc
    raise _storyboard_llm_failed_error(
        model_name,
        reason,
        ui_loc=ui_loc,
        status=default_status,
    ) from exc


def resolve_drama_llm_config(
    configs: Any,
    *,
    llm_model_config_id: UUID | None,
    parse_mode: StoryboardParseMode,
    locale: str | None = None,
    has_custom_completer: bool = False,
) -> dict | None:
    """Resolve the configured `agent` language model according to `parse_mode` and `llm_model_config_id`."""
    if parse_mode == 'rule':
        return None

    if llm_model_config_id is not None:
        if configs is None:
            if has_custom_completer:
                return {'id': str(llm_model_config_id), 'kind': 'agent', 'modelId': 'mock-director-llm', 'url': 'https://mock.local/v1'}
            raise storyboard_error('storyboard_llm_invalid_model', locale)
        target_id = str(llm_model_config_id)
        try:
            resolved = configs.resolve(target_id, 'agent')
        except Exception as err:
            raise storyboard_error('storyboard_llm_invalid_model', locale) from err
        if not resolved or resolved.get('kind') != 'agent' or (
            resolved.get('connectionType') == 'harness' and not has_custom_completer
        ):
            raise storyboard_error('storyboard_llm_invalid_model', locale)
        return dict(resolved)

    if configs is None:
        if has_custom_completer:
            return {'id': '00000000-0000-4000-8000-000000000001', 'kind': 'agent', 'modelId': 'mock-director-llm', 'url': 'https://mock.local/v1'}
        if parse_mode == 'llm':
            raise storyboard_error('storyboard_llm_unconfigured', locale)
        return None

    try:
        listed = [
            dict(item)
            for item in configs.list()
            if item.get('kind') == 'agent' and (item.get('connectionType') != 'harness' or has_custom_completer)
        ]
    except Exception:
        listed = []

    resolved_candidates: list[dict] = []
    for item in listed:
        cid = str(item.get('id') or '')
        if not cid:
            continue
        try:
            full = configs.resolve(cid, 'agent')
            if full and full.get('kind') == 'agent' and (
                full.get('connectionType') != 'harness' or has_custom_completer
            ):
                resolved_candidates.append(dict(full))
        except Exception:
            continue

    if not resolved_candidates:
        if has_custom_completer:
            return {'id': '00000000-0000-4000-8000-000000000001', 'kind': 'agent', 'modelId': 'mock-director-llm', 'url': 'https://mock.local/v1'}
        if parse_mode == 'llm':
            raise storyboard_error('storyboard_llm_unconfigured', locale)
        return None

    def rank_key(cfg: dict) -> tuple[int, int]:
        is_harness = 1 if cfg.get('connectionType') == 'harness' else 0
        mid = str(cfg.get('modelId') or '').lower()
        is_fast_chat = 0 if ('flash' in mid or 'chat' in mid or 'mini' in mid or 'haiku' in mid) else 1
        return (is_harness, is_fast_chat)

    resolved_candidates.sort(key=rank_key)
    return resolved_candidates[0]


def extract_anchored_segments(
    documents: list[tuple[UUID, str, object]],
    *,
    explicit_title: str | None,
    locale: str | None,
    extract_table_rows_fn: Callable[[object], list[tuple[str, list[tuple[str, list[str]]]]]],
    find_shot_table_header_fn: Callable[[list[tuple[str, list[str]]]], tuple[int | None, dict[str, int]]],
    split_names_fn: Callable[[str], list[str]],
    is_total_row_fn: Callable[[list[str]], bool],
    parse_duration_ms_fn: Callable[[str | None], int | None],
) -> AnchoredScriptPlan:
    """Parse uploaded script/table assets into numbered `SourceSegment`s with exact `(assetId, locator)` provenance."""
    primary_id, primary_name, _ = documents[0]
    sample_texts: list[str] = [explicit_title or '', Path(primary_name).stem]
    for _, _, body in documents[:3]:
        if isinstance(body, str):
            sample_texts.append(body[:1500])
        elif isinstance(body, dict):
            sample_texts.append(json.dumps(body, ensure_ascii=False)[:1500])
    content_locale = infer_drama_locale(*sample_texts, fallback=locale)
    copy = DRAMA_CREATION_COPY[content_locale]
    stem_title = Path(primary_name).stem.strip() or copy['default_drama_title']

    segments: list[SourceSegment] = []
    character_hints: OrderedDict[str, str] = OrderedDict()
    prop_hints: OrderedDict[str, str] = OrderedDict()
    expected_shot_rows: list[ExpectedShotRow] = []
    expected_scene_headings: list[str] = []
    expected_dialogues: list[ExpectedDialogue] = []
    inferred_title: str | None = None
    has_structured_shots = False

    def add_segment(
        *,
        asset_id: UUID,
        locator: str,
        kind: SegmentKind,
        text: str,
        shot_number_hint: str | None = None,
        explicit_duration_ms: int | None = None,
        speaker_hint: str | None = None,
        dialogue_hint: str | None = None,
    ) -> SourceSegment:
        seg_id = f'seg_{len(segments) + 1:03d}'
        seg = SourceSegment(
            segment_id=seg_id,
            asset_id=asset_id,
            locator=locator[:100],
            kind=kind,
            text=text.strip(),
            shot_number_hint=shot_number_hint,
            explicit_duration_ms=explicit_duration_ms,
            speaker_hint=speaker_hint,
            dialogue_hint=dialogue_hint,
        )
        segments.append(seg)
        return seg

    for aid, filename, content in documents:
        rows_with_locators = extract_table_rows_fn(content)
        parsed_shot_table = False
        parsed_sound_table = False

        for table_label, rows in rows_with_locators:
            header_idx, col_map = find_shot_table_header_fn(rows)
            if header_idx is None:
                continue
            if 'sound' in col_map and 'visual' not in col_map and 'dialogue' not in col_map:
                parsed_sound_table = True
                for locator, cells in rows[header_idx + 1:]:
                    if is_total_row_fn(cells):
                        continue
                    row_text = ' | '.join(c.strip() for c in cells if c.strip())
                    if row_text:
                        add_segment(asset_id=aid, locator=locator, kind='sound_cue', text=f'[SFX Row] {row_text}')
                continue

            if 'shot' in col_map or ('visual' in col_map and ('duration' in col_map or 'dialogue' in col_map)):
                parsed_shot_table = True
                has_structured_shots = True
                current_scene_title = table_label or copy['default_scene_title']
                row_counter = 0
                for locator, cells in rows[header_idx + 1:]:
                    if is_total_row_fn(cells):
                        continue

                    def get_col(role: str) -> str:
                        idx = col_map.get(role)
                        return cells[idx].strip() if idx is not None and idx < len(cells) else ''

                    scene_cell = get_col('scene')
                    if scene_cell:
                        current_scene_title = scene_cell
                    shot_num = get_col('shot')
                    visual = get_col('visual')
                    camera = get_col('camera')
                    dialogue_raw = get_col('dialogue')
                    speaker_raw = get_col('speaker')
                    chars_raw = get_col('characters')
                    sound = get_col('sound')
                    dur_raw = get_col('duration')
                    loc_raw = get_col('location')
                    props_raw = get_col('props')

                    if not any((shot_num, visual, dialogue_raw, sound)):
                        continue
                    row_counter += 1
                    label_num = shot_num or f'{row_counter:02d}'
                    explicit_ms = parse_duration_ms_fn(dur_raw)

                    for cname in split_names_fn(chars_raw):
                        character_hints.setdefault(cname, '')
                    for sp_name in split_names_fn(speaker_raw):
                        character_hints.setdefault(sp_name, '')
                    for pname in split_names_fn(props_raw):
                        prop_hints.setdefault(pname, '')

                    parts = [f'scene={current_scene_title}', f'shot={label_num}']
                    if loc_raw:
                        parts.append(f'location={loc_raw}')
                    if dur_raw:
                        parts.append(f'duration={dur_raw}')
                    if camera:
                        parts.append(f'camera={camera}')
                    if chars_raw:
                        parts.append(f'characters={chars_raw}')
                    if props_raw:
                        parts.append(f'props={props_raw}')
                    if visual:
                        parts.append(f'visual={visual}')
                    if speaker_raw:
                        parts.append(f'speaker={speaker_raw}')
                    if dialogue_raw:
                        parts.append(f'dialogue={dialogue_raw}')
                    if sound:
                        parts.append(f'sound={sound}')

                    seg = add_segment(
                        asset_id=aid,
                        locator=locator,
                        kind='shot_row',
                        text=' ; '.join(parts),
                        shot_number_hint=label_num,
                        explicit_duration_ms=explicit_ms,
                        speaker_hint=speaker_raw or None,
                        dialogue_hint=dialogue_raw or None,
                    )
                    expected_shot_rows.append(
                        ExpectedShotRow(
                            segment_id=seg.segment_id,
                            number=label_num,
                            scene_title=current_scene_title,
                            explicit_duration_ms=explicit_ms,
                            dialogue=dialogue_raw.strip() or None,
                        )
                    )
                    if dialogue_raw.strip():
                        expected_dialogues.append(
                            ExpectedDialogue(
                                segment_id=seg.segment_id,
                                speaker=speaker_raw.strip() or None,
                                text=dialogue_raw.strip(),
                            )
                        )

        is_docx_with_prose = isinstance(content, dict) and 'text' in content and bool(str(content.get('text') or '').strip())
        if (not parsed_shot_table and not parsed_sound_table) or is_docx_with_prose:
            raw_entries: list[tuple[str, str]] = []
            if isinstance(content, str):
                for l_num, raw in enumerate(content.replace('\r\n', '\n').replace('\r', '\n').split('\n'), 1):
                    stripped = raw.strip()
                    if stripped:
                        raw_entries.append((f'L{l_num}', stripped))
            elif isinstance(content, dict) and 'text' in content:
                for t_idx, tbl in enumerate(content.get('tables') or (), 1):
                    t_rows = tbl.get('rows') or []
                    if len(t_rows) < 2:
                        continue
                    hdr = ''.join(str(c).strip().lower() for c in t_rows[0])
                    is_char_tbl = any(k in hdr for k in ('角色', '人物', 'character', 'cast')) and not any(
                        k in hdr for k in ('镜号', '镜头', 'shot')
                    )
                    is_prop_tbl = any(k in hdr for k in ('道具', '物件', 'prop')) and not any(
                        k in hdr for k in ('镜号', '镜头', 'shot')
                    )
                    if is_char_tbl or is_prop_tbl:
                        for r_idx, row in enumerate(t_rows[1:], 2):
                            cells = [str(c).strip() for c in row if str(c).strip()]
                            if not cells:
                                continue
                            name_val = cells[0]
                            desc_val = '；'.join(cells[1:])
                            if is_char_tbl and len(name_val) <= 24 and not _SOUND_SOURCE_RE.match(name_val):
                                character_hints[name_val] = desc_val
                            elif is_prop_tbl and len(name_val) <= 32:
                                prop_hints[name_val] = desc_val
                            add_segment(
                                asset_id=aid,
                                locator=f'T{t_idx}R{r_idx}',
                                kind='meta',
                                text=f"{'Character' if is_char_tbl else 'Prop'}: {name_val} — {desc_val}",
                            )

                heading_levels = {
                    h['textLine']: (h['level'], h['paragraph'])
                    for h in content.get('headings') or ()
                }
                for l_num, raw in enumerate((content.get('text') or '').replace('\r\n', '\n').replace('\r', '\n').split('\n'), 1):
                    stripped = raw.strip()
                    if not stripped:
                        continue
                    h_info = heading_levels.get(l_num)
                    loc = f'P{h_info[1]}' if h_info else f'L{l_num}'
                    if h_info and h_info[0] == 1 and not _SCENE_HEADING_RE.match(stripped) and not inferred_title:
                        inferred_title = script_header(stripped, explicit_title) or stripped.lstrip('#').strip()
                        add_segment(asset_id=aid, locator=loc, kind='title', text=inferred_title)
                        continue
                    if h_info and h_info[0] >= 2 and not stripped.startswith('#'):
                        stripped = f'## {stripped}'
                    raw_entries.append((loc, stripped))
            elif isinstance(content, dict) and 'sheets' in content:
                col_re = re.compile(r'^([A-Z]{1,3})([1-9][0-9]*)$')
                for sheet in content['sheets']:
                    if sheet.get('hidden') or not sheet.get('cells'):
                        continue
                    by_row: dict[int, list[tuple[str, str]]] = {}
                    for addr, val in sheet['cells'].items():
                        m = col_re.match(addr)
                        if m and val is not None:
                            sval = str(val.get('cached') if isinstance(val, dict) else val).strip()
                            if sval:
                                by_row.setdefault(int(m.group(2)), []).append((addr, sval))
                    for r_num in sorted(by_row):
                        items = sorted(by_row[r_num], key=lambda pair: (len(re.match(r'^[A-Z]+', pair[0]).group(0)), pair[0]))
                        raw_entries.append((f"{sheet['name']}!{items[0][0]}", ' '.join(v for _, v in items)))
            elif isinstance(content, dict) and 'records' in content:
                for rec in content['records']:
                    joined = ' '.join(str(f).strip() for f in rec['fields'] if str(f).strip())
                    if joined:
                        raw_entries.append((f"L{rec['startLine']}", joined))

            if parsed_shot_table and not any(
                _SCENE_HEADING_RE.match(line) or _SHOT_HEADER_RE.match(line) for _, line in raw_entries
            ):
                continue

            in_char_bio_block = False
            current_prose_scene = copy['default_scene_title']
            explicit_shot_idx = 0

            for loc, line in raw_entries:
                if header := script_header(line, explicit_title):
                    add_segment(asset_id=aid, locator=loc, kind='meta' if inferred_title else 'title', text=line)
                    inferred_title = inferred_title or header
                    continue

                if _CHAR_BIO_HEADER_RE.match(line):
                    in_char_bio_block = True
                    add_segment(asset_id=aid, locator=loc, kind='meta', text=line)
                    continue

                if _SCENE_HEADING_RE.match(line) or (line.startswith('## ') and len(line) <= 80):
                    in_char_bio_block = False
                    heading = line.lstrip('#').strip()
                    current_prose_scene = heading
                    expected_scene_headings.append(heading)
                    add_segment(asset_id=aid, locator=loc, kind='scene_heading', text=heading)
                    continue

                cast_m = _CAST_LINE_RE.match(line)
                if cast_m:
                    if cast_m.group(1).strip():
                        in_char_bio_block = False
                        for cname in split_names_fn(cast_m.group(1)):
                            character_hints.setdefault(cname, '')
                    else:
                        in_char_bio_block = True
                    add_segment(asset_id=aid, locator=loc, kind='meta', text=line)
                    continue

                prop_m = _PROP_LINE_RE.match(line)
                if prop_m:
                    in_char_bio_block = False
                    for pname in split_names_fn(prop_m.group(1)):
                        prop_hints.setdefault(pname, '')
                    add_segment(asset_id=aid, locator=loc, kind='meta', text=line)
                    continue

                m_shot = _SHOT_HEADER_RE.match(line)
                if m_shot:
                    in_char_bio_block = False
                    has_structured_shots = True
                    explicit_shot_idx += 1
                    num_label = (m_shot.group(1) or m_shot.group(2) or f'{explicit_shot_idx:02d}').strip()
                    dur_m = _DURATION_TOKEN_RE.search(line)
                    exp_ms = round(float(dur_m.group(1)) * 1000) if dur_m else None
                    seg = add_segment(
                        asset_id=aid,
                        locator=loc,
                        kind='shot_header',
                        text=line,
                        shot_number_hint=num_label,
                        explicit_duration_ms=exp_ms,
                    )
                    expected_shot_rows.append(
                        ExpectedShotRow(
                            segment_id=seg.segment_id,
                            number=num_label,
                            scene_title=current_prose_scene,
                            explicit_duration_ms=exp_ms,
                            dialogue=None,
                        )
                    )
                    continue

                if line.startswith(('【', '[')) and line.endswith(('】', ']')):
                    add_segment(asset_id=aid, locator=loc, kind='sound_cue', text=line)
                    continue

                m_dlg = _DIALOGUE_LINE_RE.match(line)
                if m_dlg and not line.startswith(('△', '▲')) and not _SOUND_SOURCE_RE.match(m_dlg.group(1).strip()):
                    speaker_or_name = m_dlg.group(1).strip()
                    rhs = m_dlg.group(3).strip()
                    if in_char_bio_block and not expected_scene_headings:
                        character_hints[speaker_or_name] = rhs
                        add_segment(asset_id=aid, locator=loc, kind='meta', text=line)
                        continue
                    in_char_bio_block = False
                    spoken_clean = rhs.strip('“”"\'').strip()
                    character_hints.setdefault(speaker_or_name, '')
                    seg = add_segment(
                        asset_id=aid,
                        locator=loc,
                        kind='dialogue',
                        text=line,
                        speaker_hint=speaker_or_name,
                        dialogue_hint=spoken_clean,
                    )
                    if spoken_clean:
                        expected_dialogues.append(
                            ExpectedDialogue(
                                segment_id=seg.segment_id,
                                speaker=speaker_or_name,
                                text=spoken_clean,
                            )
                        )
                    continue

                in_char_bio_block = False
                add_segment(asset_id=aid, locator=loc, kind='action', text=line)

    if not segments:
        add_segment(asset_id=primary_id, locator='L1', kind='action', text=stem_title)

    unified_chars = _unify_character_hints(character_hints)
    input_mode: Literal['structured_shot_list', 'narrative_screenplay'] = (
        'structured_shot_list' if has_structured_shots and expected_shot_rows else 'narrative_screenplay'
    )
    return AnchoredScriptPlan(
        content_locale=content_locale,
        inferred_title=inferred_title,
        stem_title=stem_title,
        input_mode=input_mode,
        segments=tuple(segments),
        segment_map={seg.segment_id: seg for seg in segments},
        character_hints=unified_chars,
        prop_hints=prop_hints,
        expected_shot_rows=tuple(expected_shot_rows),
        expected_scene_headings=tuple(expected_scene_headings),
        expected_dialogues=tuple(expected_dialogues),
    )


def build_director_messages(
    plan: AnchoredScriptPlan,
    *,
    explicit_title: str | None,
    style: DramaStyleSpec,
    repair_feedback: tuple[str, str] | None = None,
) -> tuple[dict[str, str], ...]:
    """Delegate single-pass Director Skill prompt construction to `drama_director_skill.py`."""
    repair_issues = (repair_feedback[1],) if repair_feedback is not None else ()
    base_msgs = build_skill_single_pass_messages(
        plan,
        explicit_title=explicit_title,
        style=style,
        repair_issues=repair_issues,
    )
    if repair_feedback is None:
        return base_msgs
    prev_out, err_report = repair_feedback
    return (
        *base_msgs,
        {'role': 'assistant', 'content': prev_out[:24000]},
        {
            'role': 'user',
            'content': (
                f'Fix EVERY listed validation defect and return ONLY the corrected complete JSON object:\n{err_report}'
            ),
        },
    )


def _extract_json_object(raw: str) -> dict[str, Any]:
    cleaned = _THINK_BLOCK_RE.sub('', raw or '').strip()
    if not cleaned:
        raise HarnessValidationError(['Empty LLM output; expected a JSON object.'])
    fence = _CODE_FENCE_RE.search(cleaned)
    candidate = fence.group(1).strip() if fence else cleaned
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find('{')
        end = candidate.rfind('}')
        if start == -1 or end <= start:
            raise HarnessValidationError(['Output is not valid JSON; return a single JSON object.']) from None
        try:
            parsed = json.loads(candidate[start:end + 1])
        except json.JSONDecodeError as exc:
            raise HarnessValidationError([f'Malformed JSON syntax: {exc.msg} at position {exc.pos}.']) from None
    if not isinstance(parsed, dict):
        raise HarnessValidationError(['Top-level JSON value must be an object.'])
    return parsed


def validate_and_compile_llm_storyboard(
    raw_output: str,
    plan: AnchoredScriptPlan,
    *,
    explicit_title: str | None,
    style: DramaStyleSpec,
    allow_unresolved: bool = False,
    max_narrative_shots: int = 22,
) -> tuple[Storyboard, list[str]]:
    sb, notes, _ = _compile_llm_storyboard_with_diagnostics(
        raw_output,
        plan,
        explicit_title=explicit_title,
        style=style,
        allow_unresolved=allow_unresolved,
        max_narrative_shots=max_narrative_shots,
    )
    return sb, notes


def _compile_llm_storyboard_with_diagnostics(
    raw_output: str,
    plan: AnchoredScriptPlan,
    *,
    explicit_title: str | None,
    style: DramaStyleSpec,
    allow_unresolved: bool = False,
    max_narrative_shots: int = 22,
    ui_locale: str | None = None,
) -> tuple[Storyboard, list[str], list[str]]:
    """Run all 5 deterministic verification checks; when `allow_unresolved=True`, preserve incomplete fields honestly without throwing 422 or fabricating text."""
    data = _extract_json_object(raw_output)
    copy = DRAMA_CREATION_COPY[plan.content_locale]
    issues: list[str] = []
    notes: list[str] = []

    raw_scenes = data.get('scenes')
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise HarnessValidationError(['`scenes` must be a non-empty array of scene objects.'])

    raw_assets = data.get('assets')
    if raw_assets is not None and not isinstance(raw_assets, list):
        raise HarnessValidationError(['`assets` must be an array of asset objects.'])
    _ = max_narrative_shots

    assets_by_key: OrderedDict[str, DramaAssetSpec] = OrderedDict()
    key_by_kind_and_norm_name: dict[tuple[str, str], str] = {}
    raw_key_alias_to_canonical: dict[str, str] = {}
    counters = {'character': 0, 'scene': 0, 'prop': 0}

    def register_asset(
        kind: Literal['character', 'scene', 'prop'],
        name: str,
        description: str = '',
        *,
        preferred_key: str | None = None,
        preset: str | None = None,
        voice_prompt: str | None = None,
    ) -> str:
        clean_name = name.strip()[:255]
        if kind == 'scene':
            clean_name = clean_visual_entity_name(clean_name, kind='scene') or clean_name
        norm_n = _normalize_name(clean_name)
        existing_key = key_by_kind_and_norm_name.get((kind, norm_n))
        if existing_key:
            if preferred_key:
                raw_key_alias_to_canonical[preferred_key.strip()] = existing_key
            existing_spec = assets_by_key[existing_key]
            updates: dict[str, Any] = {}
            if description.strip() and len(description.strip()) > len(existing_spec.description):
                updates['description'] = description.strip()[:10000]
            if voice_prompt and not existing_spec.voicePrompt:
                updates['voicePrompt'] = voice_prompt.strip()[:500]
            if updates:
                assets_by_key[existing_key] = existing_spec.model_copy(update=updates)
            return existing_key

        counters[kind] += 1
        prefix = 'char' if kind == 'character' else kind
        candidate_key = (preferred_key or '').strip()
        if (
            not candidate_key
            or candidate_key in assets_by_key
            or not re.fullmatch(r'[A-Za-z0-9_\-\u4e00-\u9fff]{1,64}', candidate_key)
        ):
            candidate_key = _slug_asset_key(prefix, counters[kind], clean_name)
            while candidate_key in assets_by_key:
                counters[kind] += 1
                candidate_key = _slug_asset_key(prefix, counters[kind], clean_name)

        default_desc = (
            copy['char_consistency_suffix'].format(name=clean_name)
            if kind == 'character'
            else copy['scene_consistency_suffix'].format(name=clean_name)
            if kind == 'scene'
            else copy['prop_consistency_suffix'].format(name=clean_name)
        )
        eff_preset: Literal['three-view', 'four-view', 'none'] = (
            preset if preset in {'three-view', 'four-view', 'none'} else ('three-view' if kind == 'character' else 'none')
        )  # type: ignore[assignment]
        spec = DramaAssetSpec(
            key=candidate_key,
            kind=kind,
            name=clean_name,
            description=(description or '').strip()[:10000] or default_desc,
            anchor=(description or '').strip()[:5000] or default_desc,
            preset=eff_preset,
            voicePrompt=(voice_prompt or '').strip()[:500] or None,
            voiceProfile=(voice_prompt or '').strip()[:500] or None,
        )
        assets_by_key[candidate_key] = spec
        if norm_n:
            key_by_kind_and_norm_name[(kind, norm_n)] = candidate_key
        if preferred_key:
            raw_key_alias_to_canonical[preferred_key.strip()] = candidate_key
        raw_key_alias_to_canonical[candidate_key] = candidate_key
        return candidate_key

    for idx, item in enumerate(_expand_raw_l2_asset_items(raw_assets or ()), 1):
        if not isinstance(item, dict):
            issues.append(f'`assets[{idx - 1}]` must be an object.')
            continue
        kind_raw = str(item.get('kind') or '').strip().lower()
        if kind_raw == 'location':
            kind_raw = 'scene'
        if kind_raw not in {'character', 'scene', 'prop'}:
            issues.append(f"`assets[{idx - 1}].kind` ('{item.get('kind')}') must be 'character', 'scene', or 'prop'.")
            continue
        name_raw = str(item.get('name') or '').strip()
        if not name_raw:
            issues.append(f'`assets[{idx - 1}].name` must be non-empty.')
            continue
        anchor_raw = str(item.get('anchor') or item.get('description') or '').strip()
        vp_raw = str(item.get('voiceProfile') or item.get('voicePrompt') or '').strip() or None
        akey = register_asset(
            kind_raw,  # type: ignore[arg-type]
            name_raw,
            anchor_raw,
            preferred_key=str(item.get('key') or '').strip() or None,
            preset=str(item.get('preset') or '').strip() or None,
            voice_prompt=vp_raw,
        )
        cur_spec = assets_by_key[akey]
        extra_l2: dict[str, Any] = {}
        if anchor_raw:
            extra_l2['anchor'] = anchor_raw[:5000]
        if isinstance(item.get('baseOutfit'), str) and item['baseOutfit'].strip():
            extra_l2['baseOutfit'] = item['baseOutfit'].strip()[:2000]
        if isinstance(item.get('stateOutfits'), dict) and item['stateOutfits']:
            extra_l2['stateOutfits'] = {
                str(k).strip()[:120]: (
                    sanitize_visual_state_snapshot(str(v).strip(), locale=plan.content_locale) or str(v).strip()
                )[:1000]
                for k, v in item['stateOutfits'].items()
                if str(k).strip() and str(v).strip()
            }
        if isinstance(item.get('externalizedTraits'), list) and item['externalizedTraits']:
            extra_l2['externalizedTraits'] = tuple(
                str(t).strip()[:300] for t in item['externalizedTraits'][:4] if str(t).strip()
            )
        if isinstance(item.get('spatialTopology'), str) and item['spatialTopology'].strip():
            extra_l2['spatialTopology'] = item['spatialTopology'].strip()[:2000]
        if isinstance(item.get('timeStates'), dict) and item['timeStates']:
            extra_l2['timeStates'] = {
                str(k).strip()[:120]: (
                    sanitize_visual_state_snapshot(str(v).strip(), locale=plan.content_locale) or str(v).strip()
                )[:1000]
                for k, v in item['timeStates'].items()
                if str(k).strip() and str(v).strip()
            }
        if isinstance(item.get('ownerRef'), str) and item['ownerRef'].strip():
            extra_l2['ownerRef'] = item['ownerRef'].strip()[:120]
        if isinstance(item.get('appearingScenes'), list) and item['appearingScenes']:
            extra_l2['appearingScenes'] = tuple(
                str(s).strip()[:64] for s in item['appearingScenes'] if str(s).strip()
            )
        if isinstance(item.get('stateVariants'), dict) and item['stateVariants']:
            extra_l2['stateVariants'] = {
                str(k).strip()[:120]: (
                    sanitize_visual_state_snapshot(str(v).strip(), locale=plan.content_locale) or str(v).strip()
                )[:1000]
                for k, v in item['stateVariants'].items()
                if str(k).strip() and str(v).strip()
            }
        if bool(item.get('isPlotCritical') or item.get('plotCritical') or item.get('is_plot_critical')):
            extra_l2['isPlotCritical'] = True
        if item.get('isEnsemble') is True:
            extra_l2['isEnsemble'] = True
        if isinstance(item.get('baseStateLabel'), str) and item['baseStateLabel'].strip():
            extra_l2['baseStateLabel'] = item['baseStateLabel'].strip()[:80]
        if isinstance(item.get('stateEffectiveShots'), dict) and item['stateEffectiveShots']:
            extra_l2['stateEffectiveShots'] = {
                str(k).strip()[:120]: str(v).strip()[:64]
                for k, v in item['stateEffectiveShots'].items()
                if str(k).strip() and str(v).strip()
            }
        if isinstance(item.get('visualForbidden'), str) and item['visualForbidden'].strip():
            extra_l2['visualForbidden'] = item['visualForbidden'].strip()[:2000]
        if extra_l2:
            assets_by_key[akey] = cur_spec.model_copy(update=extra_l2)

    hint_chars_by_norm = {_normalize_name(name): (name, bio) for name, bio in plan.character_hints.items() if _normalize_name(name)}
    hint_props_by_norm = {_normalize_name(name): (name, desc) for name, desc in plan.prop_hints.items() if _normalize_name(name)}

    def _unwrap_ref_token_and_state(raw_ref: Any) -> tuple[str, str | None]:
        explicit_st: str | None = None
        if isinstance(raw_ref, dict):
            raw_st = raw_ref.get('stateKey')
            if isinstance(raw_st, str) and raw_st.strip():
                explicit_st = raw_st.strip()
            raw_ref = raw_ref.get('assetKey') or raw_ref.get('key') or raw_ref.get('name') or ''
        if not isinstance(raw_ref, str):
            return '', explicit_st
        raw_s = str(raw_ref).strip()
        if not raw_s or any(ch in raw_s for ch in '{}[]'):
            return '', explicit_st
        base_tok, parsed_st, _ = parse_entity_token(raw_s, known_keys=assets_by_key.keys())
        return base_tok, (explicit_st or parsed_st)

    def _unwrap_ref_token(raw_ref: Any) -> str:
        tok, _ = _unwrap_ref_token_and_state(raw_ref)
        return tok

    def resolve_asset_ref(raw_ref: Any, expected_kind: Literal['character', 'scene', 'prop'], shot_label: str) -> str | None:
        token = _unwrap_ref_token(raw_ref)
        if not token:
            return None
        mapped = raw_key_alias_to_canonical.get(token)
        if mapped and mapped in assets_by_key:
            actual_kind = assets_by_key[mapped].kind
            if actual_kind != expected_kind:
                issues.append(
                    f"Shot '{shot_label}' binds {expected_kind} reference '{token}' to asset '{mapped}' of kind '{actual_kind}'."
                )
                return None
            return mapped
        norm_t = _normalize_name(token)
        by_name = key_by_kind_and_norm_name.get((expected_kind, norm_t))
        if by_name:
            return by_name
        is_opaque_id = bool(re.match(r'^(?:char|scene|prop|loc|asset)(?:[_-][A-Za-z0-9_-]+|[0-9]+)(?:[:@].*)?$', token, re.IGNORECASE))
        if expected_kind == 'character' and norm_t in hint_chars_by_norm:
            orig_name, bio = hint_chars_by_norm[norm_t]
            return register_asset('character', orig_name, bio)
        if expected_kind == 'prop' and norm_t in hint_props_by_norm:
            orig_name, pdesc = hint_props_by_norm[norm_t]
            return register_asset('prop', orig_name, pdesc)
        if expected_kind == 'scene' and not is_opaque_id:
            return register_asset('scene', token)
        if not is_opaque_id and len(token) <= 24 and not _SOUND_SOURCE_RE.match(token):
            return register_asset(expected_kind, token)

        issues.append(
            f"Shot '{shot_label}' references undefined {expected_kind} key '{token}' which is missing from `assets`."
        )
        return None

    episode_id = str(data.get('episodeId') or '1').strip()[:32] or '1'
    valid_l3_funcs = {
        '钩子', '铺垫', '冲突', '升级', '反转', '收尾钩',
        'hook', 'setup', 'conflict', 'escalation', 'reversal', 'cliffhanger',
    }
    raw_l3_list = data.get('l3Segments') if isinstance(data.get('l3Segments'), list) else []
    parsed_l3_by_id: OrderedDict[str, L3Segment] = OrderedDict()
    for l3_idx, raw_seg in enumerate(raw_l3_list, 1):
        if not isinstance(raw_seg, dict):
            continue
        s_sc_id = str(raw_seg.get('sceneId') or f'{episode_id}-1').strip()[:64]
        s_id = str(raw_seg.get('id') or f'{s_sc_id}-seg{l3_idx}').strip()[:80]
        s_title = str(raw_seg.get('sceneTitle') or s_sc_id).strip()[:160]
        fn_raw = str(raw_seg.get('function') or '').strip()
        fn_val: L3FunctionKind = fn_raw if fn_raw in valid_l3_funcs else ('setup' if plan.content_locale == 'en-US' else '铺垫')  # type: ignore[assignment]
        ev_txt = str(raw_seg.get('event') or s_title).strip()[:400]
        em_txt = str(raw_seg.get('emotionCurve') or ('起点→落点' if plan.content_locale == 'zh-CN' else 'Start -> End')).strip()[:160]
        try:
            b_sec = max(2.0, min(600.0, float(raw_seg.get('budgetSec') or 12.0)))
        except (TypeError, ValueError):
            b_sec = 12.0
        seg_locs: list[str] = []
        for rsid in (raw_seg.get('segmentIds') or ()):
            sobj = plan.segment_map.get(str(rsid).strip())
            if sobj and sobj.locator not in seg_locs:
                seg_locs.append(sobj.locator)
        raw_arch = str(raw_seg.get('segmentArchetype') or '').strip().lower()
        seg_arch = raw_arch if raw_arch in {'establish', 'clash', 'climax', 'suspense'} else None
        parsed_l3_by_id[s_id] = L3Segment(
            id=s_id,
            sceneId=s_sc_id,
            sceneTitle=s_title,
            function=fn_val,
            event=ev_txt,
            emotionCurve=em_txt,
            budgetSec=b_sec,
            sourceLocators=tuple(seg_locs),
            segmentArchetype=seg_arch,  # type: ignore[arg-type]
        )

    expected_row_by_num = {row.number: row for row in plan.expected_shot_rows}
    scenes_compiled: list[Scene] = []
    output_shot_numbers: list[str] = []
    shot_ids_by_l3: dict[str, list[str]] = {}
    global_shot_idx = 0

    for sc_idx, raw_sc in enumerate(raw_scenes, 1):
        if not isinstance(raw_sc, dict):
            issues.append(f'`scenes[{sc_idx - 1}]` must be an object.')
            continue
        sc_id = str(raw_sc.get('sceneId') or f'{episode_id}-{sc_idx}').strip()[:64] or f'{episode_id}-{sc_idx}'
        sc_title = str(raw_sc.get('title') or '').strip()[:100] or (
            f'Scene {sc_idx}' if plan.content_locale == 'en-US' else f'第{sc_idx}场'
        )
        raw_shots = raw_sc.get('shots')
        if (not isinstance(raw_shots, list) or not raw_shots) and isinstance(raw_sc.get('clips'), list):
            raw_shots = _flatten_clip_objects_to_shots(
                raw_sc['clips'],
                scene_id=sc_id,
                next_shot_index=1,
            )
        if not isinstance(raw_shots, list) or not raw_shots:
            issues.append(f"Scene '{sc_title}' must contain a non-empty `shots` array.")
            continue

        default_scene_asset_key = key_by_kind_and_norm_name.get(('scene', _normalize_name(sc_title)))
        default_l3_for_scene = next(
            (seg_k for seg_k, seg_v in parsed_l3_by_id.items() if seg_v.sceneId == sc_id),
            None,
        )
        compiled_shots: list[Shot] = []
        active_overlay_text: str | None = None

        for sh_idx, raw_sh_orig in enumerate(raw_shots, 1):
            if not isinstance(raw_sh_orig, dict):
                issues.append(f"`scenes[{sc_idx - 1}].shots[{sh_idx - 1}]` must be an object.")
                continue
            raw_sh = _normalize_raw_shot_aliases(raw_sh_orig)
            global_shot_idx += 1
            default_num = f'{sc_id}-{sh_idx:02d}' if (raw_l3_list or raw_sc.get('sceneId')) else f'{sh_idx:02d}'
            num_str = str(raw_sh.get('number') or default_num).strip()[:100] or default_num
            output_shot_numbers.append(num_str)

            raw_shot_prose_early = str(raw_sh.get('shotProse') or '').strip()
            first_frame_str = str(raw_sh.get('firstFrame') or '').strip()
            action_landing_str = str(raw_sh.get('actionAndLanding') or '').strip()
            visual_prompt = static_opening_frame(first_frame_str, raw_shot_prose_early)
            motion_prompt = action_landing_str or raw_shot_prose_early
            if not action_landing_str and raw_sh.get('dialogueSpec'):
                line = raw_sh['dialogueSpec'].get('line') if isinstance(raw_sh['dialogueSpec'], dict) else None
                if line:
                    motion_prompt = re.sub(
                        rf"""["“‘「']{re.escape(str(line).strip())}["”’」']""", '', motion_prompt,
                    ).strip(' ，,：:')
            if not visual_prompt or first_frame_str != visual_prompt or (raw_shot_prose_early and visual_prompt == motion_prompt):
                issues.append(f"Shot '{num_str}' is missing a non-empty `firstFrame` or `visualPrompt` (static composition only).")
            if not motion_prompt:
                issues.append(f"Shot '{num_str}' is missing a non-empty `actionAndLanding`.")
            first_frame_str = visual_prompt
            action_landing_str = motion_prompt

            framing_str, sz_part, ang_part = _shot_framing(raw_sh.get('shotSizeAndAngle'))
            cam_move_str = str(raw_sh.get('cameraMove') or '').strip()[:300] or None
            lighting_str = str(raw_sh.get('lighting') or '').strip()[:500] or None
            continuity_str = str(raw_sh.get('continuityFromPrev') or '').strip()[:1000] or None

            raw_dspec = raw_sh.get('dialogueSpec')
            dspec_compiled: ShotDialogueSpec | None = None
            raw_dialogue = raw_sh.get('dialogue')
            dialogue_str: str | None = None

            if isinstance(raw_dspec, dict):
                raw_sp_lbl = str(raw_dspec.get('speakerLabel') or raw_dspec.get('speakerName') or '').strip()
                raw_sp_ref = str(
                    raw_dspec.get('speakerRef')
                    or raw_dspec.get('speaker')
                    or raw_dspec.get('speakerKey')
                    or raw_dspec.get('character')
                    or ''
                ).strip()
                known_char_names = [a.name for a in assets_by_key.values() if a.kind == 'character']
                line_val = strip_leading_speaker_prefix(
                    str(raw_dspec.get('line') or '').strip(),
                    (*known_char_names, raw_sp_lbl) if raw_sp_lbl else known_char_names,
                )
                if line_val and line_val.lower() not in {'null', 'none', '无', '（无）', '(无)'}:
                    dialogue_str = line_val
                    dm_raw = str(raw_dspec.get('deliveryMode') or 'on_screen').strip()
                    dm_val = dm_raw if dm_raw in {'on_screen', 'off_screen', 'voiceover'} else 'on_screen'
                    dspec_compiled = ShotDialogueSpec(
                        speakerRef=raw_sp_ref or None,
                        speakerLabel=raw_sp_lbl or None,
                        emotionTone=str(raw_dspec.get('emotionTone') or '').strip() or None,
                        deliveryMode=dm_val,  # type: ignore[arg-type]
                        isContinuation=bool(raw_dspec.get('isContinuation', False)),
                        line=line_val,
                    )
            elif isinstance(raw_dialogue, dict):
                line_val = str(raw_dialogue.get('line') or '').strip().strip('“”"\'').strip()
                if line_val and line_val.lower() not in {'null', 'none', '无', '（无）', '(无)'}:
                    dialogue_str = line_val
                    dm_raw = str(raw_dialogue.get('deliveryMode') or 'on_screen').strip()
                    dm_val = dm_raw if dm_raw in {'on_screen', 'off_screen', 'voiceover'} else 'on_screen'
                    dspec_compiled = ShotDialogueSpec(
                        speakerRef=str(raw_dialogue.get('speakerRef') or '').strip() or None,
                        speakerLabel=str(raw_dialogue.get('speakerLabel') or '').strip() or None,
                        emotionTone=str(raw_dialogue.get('emotionTone') or '').strip() or None,
                        deliveryMode=dm_val,  # type: ignore[arg-type]
                        isContinuation=bool(raw_dialogue.get('isContinuation', False)),
                        line=line_val,
                    )
            elif isinstance(raw_dialogue, str):
                cleaned_dlg = raw_dialogue.strip().strip('“”"\'').strip()
                if cleaned_dlg and cleaned_dlg.lower() not in {'null', 'none', '无', '（无）', '(无)'}:
                    dialogue_str = cleaned_dlg

            sound_raw = raw_sh.get('soundAndEdit') or raw_sh.get('soundCue')
            sound_str: str | None = None
            if isinstance(sound_raw, str):
                cleaned_snd = sound_raw.strip()
                if cleaned_snd and cleaned_snd.lower() not in {'null', 'none', '无'}:
                    sound_str = cleaned_snd[:4000]

            ov_raw = raw_sh.get('overlayText')
            if isinstance(ov_raw, dict):
                ov_raw = ov_raw.get('screenText') or ov_raw.get('text') or ov_raw.get('content')
            ov_cont = bool(raw_sh.get('overlayContinueFromPrev', False))
            ov_str: str | None = None
            if isinstance(ov_raw, str):
                c_ov = ov_raw.strip()
                if c_ov.startswith('{') and c_ov.endswith('}'):
                    try:
                        ov_parsed = json.loads(c_ov)
                        if isinstance(ov_parsed, dict):
                            c_ov = str(
                                ov_parsed.get('screenText') or ov_parsed.get('text') or ov_parsed.get('content') or ''
                            ).strip()
                    except ValueError:
                        pass
                if c_ov in {'延续上镜字幕', '延续上镜', 'Continue previous subtitle'}:
                    ov_cont = True
                    ov_str = active_overlay_text
                elif c_ov and c_ov.lower() not in {'null', 'none', '无'}:
                    ov_str = c_ov[:1000]
                    active_overlay_text = ov_str
                else:
                    active_overlay_text = None
            elif ov_cont:
                ov_str = active_overlay_text
            else:
                active_overlay_text = None

            raw_env_ref = raw_sh.get('environmentRef')
            env_tok_clean, env_state_key = _unwrap_ref_token_and_state(
                raw_env_ref if raw_env_ref is not None else raw_sh.get('sceneKey')
            )
            resolved_scene_key = resolve_asset_ref(env_tok_clean, 'scene', num_str) if env_tok_clean else None
            compiled_env_ref: ShotAssetStateRef | None = None
            if resolved_scene_key is not None:
                compiled_env_ref = ShotAssetStateRef(
                    assetKey=ensure_at_prefix(resolved_scene_key),
                    stateKey=str(env_state_key).strip() or None if env_state_key else None,
                )
            elif env_tok_clean and allow_unresolved:
                compiled_env_ref = ShotAssetStateRef(
                    assetKey=f'@unregistered:{env_tok_clean}',
                    stateKey=str(env_state_key).strip() or None if env_state_key else None,
                )
            elif not allow_unresolved:
                if default_scene_asset_key is None:
                    default_scene_asset_key = register_asset('scene', sc_title)
                resolved_scene_key = default_scene_asset_key
                compiled_env_ref = ShotAssetStateRef(
                    assetKey=ensure_at_prefix(resolved_scene_key),
                    stateKey=str(env_state_key).strip() or None if env_state_key else None,
                )

            compiled_subj_refs: list[ShotAssetStateRef] = []
            compiled_counter_refs: list[str] = []
            resolved_chars: list[str] = []
            compiled_prop_refs: list[ShotAssetStateRef] = []
            resolved_props: list[str] = []

            def peek_registered_asset_key(raw_ref: Any) -> str | None:
                tok = _unwrap_ref_token(raw_ref)
                if not tok:
                    return None
                mapped_k = raw_key_alias_to_canonical.get(tok)
                if mapped_k and mapped_k in assets_by_key:
                    return mapped_k
                norm_tok = _normalize_name(tok)
                for cand_kind in ('character', 'prop', 'scene'):
                    found_k = key_by_kind_and_norm_name.get((cand_kind, norm_tok))
                    if found_k:
                        return found_k
                return None

            for raw_sr in (raw_sh.get('subjectRefs') if isinstance(raw_sh.get('subjectRefs'), list) else ()):
                sr_tok, sr_st = _unwrap_ref_token_and_state(raw_sr)
                st_clean = str(sr_st).strip() or None if sr_st else None
                known_k = peek_registered_asset_key(sr_tok)
                if known_k and assets_by_key[known_k].kind == 'prop':
                    compiled_prop_refs.append(ShotAssetStateRef(assetKey=ensure_at_prefix(known_k), stateKey=st_clean))
                    if known_k not in resolved_props:
                        resolved_props.append(known_k)
                    continue
                if known_k and assets_by_key[known_k].kind == 'scene':
                    continue
                ck = resolve_asset_ref(sr_tok, 'character', num_str)
                if ck:
                    compiled_subj_refs.append(
                        ShotAssetStateRef(
                            assetKey=ensure_at_prefix(ck),
                            stateKey=st_clean,
                        )
                    )
                    if ck not in resolved_chars:
                        resolved_chars.append(ck)
                elif allow_unresolved and sr_tok:
                    compiled_subj_refs.append(
                        ShotAssetStateRef(
                            assetKey=f'@unregistered:{sr_tok}',
                            stateKey=st_clean,
                        )
                    )

            for raw_cr in (raw_sh.get('counterpartRefs') if isinstance(raw_sh.get('counterpartRefs'), list) else ()):
                known_k = peek_registered_asset_key(raw_cr)
                if known_k and assets_by_key[known_k].kind == 'prop':
                    if known_k not in resolved_props:
                        resolved_props.append(known_k)
                        compiled_prop_refs.append(ShotAssetStateRef(assetKey=ensure_at_prefix(known_k)))
                    continue
                if known_k and assets_by_key[known_k].kind == 'scene':
                    continue
                ck = resolve_asset_ref(raw_cr, 'character', num_str)
                if ck:
                    at_ck = ensure_at_prefix(ck)
                    if at_ck not in compiled_counter_refs:
                        compiled_counter_refs.append(at_ck)
                    if ck not in resolved_chars:
                        resolved_chars.append(ck)

            char_list_raw = raw_sh.get('characterKeys')
            if char_list_raw is not None and not isinstance(char_list_raw, list):
                issues.append(f"Shot '{num_str}' `characterKeys` must be an array.")
                char_list_raw = []
            for cref in char_list_raw or ():
                known_k = peek_registered_asset_key(cref)
                if known_k and assets_by_key[known_k].kind == 'prop':
                    if known_k not in resolved_props:
                        resolved_props.append(known_k)
                        compiled_prop_refs.append(ShotAssetStateRef(assetKey=ensure_at_prefix(known_k)))
                    continue
                if known_k and assets_by_key[known_k].kind == 'scene':
                    continue
                ck = resolve_asset_ref(cref, 'character', num_str)
                if ck and ck not in resolved_chars:
                    resolved_chars.append(ck)
                    if not compiled_subj_refs:
                        compiled_subj_refs.append(ShotAssetStateRef(assetKey=ensure_at_prefix(ck)))
                    elif ensure_at_prefix(ck) not in compiled_counter_refs:
                        compiled_counter_refs.append(ensure_at_prefix(ck))

            speaker_input = (
                dspec_compiled.speakerRef
                if (dspec_compiled and dspec_compiled.speakerRef)
                else (
                    dspec_compiled.speakerLabel
                    if (dspec_compiled and dspec_compiled.speakerLabel)
                    else raw_sh.get('speakerKey')
                )
            )
            if not speaker_input and dialogue_str:
                candidates = {exp.speaker for exp in plan.expected_dialogues
                              if exp.speaker and exp.text.strip() == dialogue_str}
                cited = {exp.speaker for exp in plan.expected_dialogues if exp.speaker
                         and exp.segment_id in (raw_sh.get('segmentIds') or ())}
                if len(cited) == 1:
                    speaker_input = cited.pop()
                elif len(candidates) == 1:
                    speaker_input = candidates.pop()
            known_sp = peek_registered_asset_key(speaker_input)
            resolved_speaker = (
                None
                if (known_sp and assets_by_key[known_sp].kind != 'character')
                else resolve_asset_ref(speaker_input, 'character', num_str)
            )
            if resolved_speaker:
                if resolved_speaker not in resolved_chars:
                    resolved_chars.append(resolved_speaker)
                if dspec_compiled is not None:
                    dspec_compiled = dspec_compiled.model_copy(
                        update={
                            'speakerRef': ensure_at_prefix(resolved_speaker),
                            'speakerLabel': dspec_compiled.speakerLabel or assets_by_key[resolved_speaker].name,
                        }
                    )
                elif dialogue_str:
                    dspec_compiled = ShotDialogueSpec(
                        speakerRef=ensure_at_prefix(resolved_speaker),
                        speakerLabel=assets_by_key[resolved_speaker].name,
                        deliveryMode='on_screen',
                        line=dialogue_str,
                    )
            elif dialogue_str and dspec_compiled is None:
                dspec_compiled = ShotDialogueSpec(deliveryMode='voiceover', line=dialogue_str)

            for raw_pr in (raw_sh.get('propStateRefs') if isinstance(raw_sh.get('propStateRefs'), list) else ()):
                pr_tok, pr_st = _unwrap_ref_token_and_state(raw_pr)
                known_k = peek_registered_asset_key(pr_tok)
                if known_k and assets_by_key[known_k].kind == 'character':
                    if known_k not in resolved_chars:
                        resolved_chars.append(known_k)
                    continue
                if known_k and assets_by_key[known_k].kind == 'scene':
                    continue
                pk = resolve_asset_ref(pr_tok, 'prop', num_str)
                if pk:
                    compiled_prop_refs.append(
                        ShotAssetStateRef(
                            assetKey=ensure_at_prefix(pk),
                            stateKey=str(pr_st).strip() or None if pr_st else None,
                        )
                    )
                    if pk not in resolved_props:
                        resolved_props.append(pk)
                elif allow_unresolved and pr_tok:
                    compiled_prop_refs.append(
                        ShotAssetStateRef(
                            assetKey=f'@unregistered:{pr_tok}',
                            stateKey=str(pr_st).strip() or None if pr_st else None,
                        )
                    )

            prop_list_raw = raw_sh.get('propKeys')
            if prop_list_raw is not None and not isinstance(prop_list_raw, list):
                issues.append(f"Shot '{num_str}' `propKeys` must be an array.")
                prop_list_raw = []
            for pref in prop_list_raw or ():
                pref_tok, pref_st = _unwrap_ref_token_and_state(pref)
                known_k = peek_registered_asset_key(pref_tok)
                if known_k and assets_by_key[known_k].kind == 'character':
                    if known_k not in resolved_chars:
                        resolved_chars.append(known_k)
                    continue
                if known_k and assets_by_key[known_k].kind == 'scene':
                    continue
                pk = resolve_asset_ref(pref_tok, 'prop', num_str)
                if pk and pk not in resolved_props:
                    resolved_props.append(pk)
                    compiled_prop_refs.append(
                        ShotAssetStateRef(
                            assetKey=ensure_at_prefix(pk),
                            stateKey=str(pref_st).strip() or None if pref_st else None,
                        )
                    )

            combined_shot_prose = ' '.join(
                str(text) for text in (first_frame_str, action_landing_str, visual_prompt, dialogue_str, raw_sh.get('shotProse'))
                if text
            )
            inline_keys = {
                strip_at_prefix(tok, assets_by_key) for tok in scan_at_entity_keys(combined_shot_prose, assets_by_key)
            }
            for p_spec in assets_by_key.values():
                if p_spec.kind == 'prop' and (p_spec.name in combined_shot_prose or p_spec.key in inline_keys) and p_spec.key not in resolved_props:
                    resolved_props.append(p_spec.key)
                    compiled_prop_refs.append(ShotAssetStateRef(assetKey=ensure_at_prefix(p_spec.key)))

            if resolved_speaker and dialogue_str:
                sp_spec = assets_by_key[resolved_speaker]
                if not sp_spec.voicePrompt and not sp_spec.voiceProfile:
                    default_vp = (
                        f'{sp_spec.name}自然清晰的角色对白声线，情绪贴合剧情语境'
                        if plan.content_locale == 'zh-CN'
                        else f'Clear, expressive character voice for {sp_spec.name} matching dramatic tone'
                    )
                    assets_by_key[resolved_speaker] = sp_spec.model_copy(
                        update={'voicePrompt': default_vp, 'voiceProfile': default_vp}
                    )

            seg_ids_raw = raw_sh.get('segmentIds')
            if not isinstance(seg_ids_raw, list) or not seg_ids_raw:
                matched_row = expected_row_by_num.get(num_str)
                if matched_row is not None:
                    seg_ids_raw = [matched_row.segment_id]
                else:
                    issues.append(
                        f"Shot '{num_str}' must supply non-empty `segmentIds` chosen from "
                        f"[{plan.segments[0].segment_id}..{plan.segments[-1].segment_id}]."
                    )
                    if not allow_unresolved:
                        continue
                    seg_ids_raw = []

            citations: list[Citation] = []
            invalid_seg_ids: list[str] = []
            referenced_segments: list[SourceSegment] = []
            for raw_sid in seg_ids_raw:
                sid = str(raw_sid).strip()
                seg_obj = plan.segment_map.get(sid)
                if seg_obj is None:
                    invalid_seg_ids.append(sid)
                    continue
                referenced_segments.append(seg_obj)
                cit = Citation(assetId=seg_obj.asset_id, locator=seg_obj.locator)
                if cit not in citations:
                    citations.append(cit)

            if invalid_seg_ids:
                issues.append(
                    f"Shot '{num_str}' cited unknown/hallucinated `segmentIds` {invalid_seg_ids}; "
                    f"valid IDs are {plan.segments[0].segment_id}..{plan.segments[-1].segment_id}."
                )
                if not allow_unresolved:
                    continue
            if not citations:
                issues.append(f"Shot '{num_str}' resolved zero valid source citations.")
                if not allow_unresolved:
                    continue
                fb_seg = plan.segments[0]
                citations.append(Citation(assetId=fb_seg.asset_id, locator=fb_seg.locator))

            explicit_source_ms = next(
                (s.explicit_duration_ms for s in referenced_segments if s.explicit_duration_ms is not None),
                None,
            )
            if explicit_source_ms is None and num_str in expected_row_by_num:
                explicit_source_ms = expected_row_by_num[num_str].explicit_duration_ms

            dur_ms = parse_stream_duration_ms(raw_sh.get('durationMs'))
            if explicit_source_ms is not None:
                dur_ms = explicit_source_ms
            elif dur_ms is None:
                est_speech_ms = estimate_dialogue_duration_ms(dialogue_str) if dialogue_str else 0
                dur_ms = max(3000, int(math.ceil((est_speech_ms + 800) / 500.0) * 500)) if est_speech_ms > 0 else 4000

            assigned_l3_id = str(raw_sh.get('segmentId') or '').strip() or default_l3_for_scene
            if assigned_l3_id and assigned_l3_id in parsed_l3_by_id:
                shot_ids_by_l3.setdefault(assigned_l3_id, []).append(num_str)
            else:
                assigned_l3_id = None

            pinned_revs: dict[str, int] = {}
            for ak in (resolved_scene_key, *resolved_chars, *resolved_props):
                if ak and ak in assets_by_key:
                    pinned_revs[ak] = assets_by_key[ak].revision

            speaker_name = assets_by_key[resolved_speaker].name if resolved_speaker else ''
            placeholder_vis = (
                '[Missing opening frame]' if plan.content_locale == 'en-US' else '[起始画面未生成，待补充]'
            )
            text_lines = [copy['visual_prefix'].format(value=visual_prompt or placeholder_vis)]
            if dialogue_str:
                if speaker_name:
                    text_lines.append(f"{speaker_name}{copy['speaker_sep']}{dialogue_str}")
                else:
                    text_lines.append(copy['dialogue_prefix'].format(value=dialogue_str))
            if sound_str:
                text_lines.append(copy['sound_prefix'].format(value=sound_str))

            raw_tension = raw_sh.get('tensionIntensity')
            tension_val: int | None = None
            if isinstance(raw_tension, (int, float)) and not isinstance(raw_tension, bool):
                tension_val = max(1, min(10, int(round(float(raw_tension)))))
            raw_sh_arch = str(raw_sh.get('segmentArchetype') or '').strip().lower()
            sh_arch_val = raw_sh_arch if raw_sh_arch in {'establish', 'clash', 'climax', 'suspense'} else None
            raw_cam_kind = str(raw_sh.get('cameraMovementKind') or '').strip().lower()
            cam_kind_val = raw_cam_kind if raw_cam_kind in {'static', 'single', 'compound'} else None
            raw_ftag = raw_sh.get('foreshadowingTag')
            ftag_val: ForeshadowingTag | None = None
            if isinstance(raw_ftag, dict):
                f_role = str(raw_ftag.get('role') or '').strip().lower()
                f_pair = str(raw_ftag.get('pairId') or '').strip()[:80]
                raw_f_ak = str(raw_ftag.get('assetKey') or '').strip()
                resolved_f_ak: str | None = None
                if raw_f_ak and raw_f_ak.lower() not in {'null', 'none'}:
                    cand_f_pk = resolve_asset_ref(raw_f_ak, 'prop', num_str)
                    if cand_f_pk:
                        resolved_f_ak = ensure_at_prefix(cand_f_pk)
                        if cand_f_pk not in resolved_props:
                            resolved_props.append(cand_f_pk)
                    elif allow_unresolved:
                        resolved_f_ak = f'@unregistered:{strip_at_prefix(raw_f_ak)}'
                if f_role in {'plant', 'payoff'} and f_pair:
                    ftag_val = ForeshadowingTag(role=f_role, pairId=f_pair, assetKey=resolved_f_ak)  # type: ignore[arg-type]

            compiled_shots.append(
                Shot(
                    number=num_str,
                    durationMs=dur_ms,
                    text='\n'.join(text_lines),
                    sources=tuple(citations),
                    shotKey=f's{sc_idx:02d}_sh{global_shot_idx:03d}',
                    characterKeys=tuple(resolved_chars),
                    sceneKey=resolved_scene_key,
                    propKeys=tuple(resolved_props),
                    visualPrompt=visual_prompt[:20000] if visual_prompt else None,
                    motionPrompt=motion_prompt[:20000] if motion_prompt else None,
                    speakerKey=resolved_speaker,
                    dialogue=dialogue_str,
                    soundCue=sound_str,
                    sceneId=sc_id,
                    segmentId=assigned_l3_id,
                    shotSizeAndAngle=framing_str,
                    shotSize=sz_part,
                    cameraAngle=ang_part,
                    cameraMove=cam_move_str,
                    subjectRefs=tuple(compiled_subj_refs),
                    counterpartRefs=tuple(compiled_counter_refs),
                    environmentRef=compiled_env_ref,
                    propStateRefs=tuple(compiled_prop_refs),
                    lighting=lighting_str,
                    firstFrame=first_frame_str[:10000] if first_frame_str else None,
                    actionAndLanding=action_landing_str[:10000] if action_landing_str else None,
                    dialogueSpec=dspec_compiled,
                    soundAndEdit=sound_str,
                    continuityFromPrev=continuity_str,
                    overlayText=ov_str,
                    overlayContinueFromPrev=ov_cont,
                    pinnedAssetRevisions=pinned_revs,
                    tensionIntensity=tension_val,
                    segmentArchetype=sh_arch_val,  # type: ignore[arg-type]
                    foreshadowingTag=ftag_val,
                    cameraMovementKind=cam_kind_val,  # type: ignore[arg-type]
                    **_direct_shot_fields(raw_sh, peek_registered_asset_key),
                )
            )

        if compiled_shots:
            scenes_compiled.append(Scene(sceneId=sc_id, title=sc_title, shots=tuple(compiled_shots)))

    if plan.input_mode == 'structured_shot_list' and plan.expected_shot_rows:
        expected_nums = [r.number for r in plan.expected_shot_rows]
        if output_shot_numbers != expected_nums:
            issues.append(
                f'Structured shot-list order mismatch: expected shot numbers {expected_nums}, '
                f'but received {output_shot_numbers}. Preserve every original shot number in order.'
            )

    if plan.input_mode == 'narrative_screenplay' and len(plan.expected_scene_headings) >= 2:
        if len(scenes_compiled) < len(plan.expected_scene_headings):
            issues.append(
                f'Script contains {len(plan.expected_scene_headings)} scene headings '
                f'({list(plan.expected_scene_headings)}), but only {len(scenes_compiled)} scene(s) were returned. '
                'Do not drop scenes.'
            )

    expected_spoken_specs = tuple(
        ExpectedSpokenLineSpec(
            segmentId=exp.segment_id,
            locator=plan.segment_map[exp.segment_id].locator if exp.segment_id in plan.segment_map else None,
            speaker=exp.speaker,
            line=exp.text,
        )
        for exp in plan.expected_dialogues
        if exp.text.strip()
    )

    expected_sources = tuple(
        Citation(assetId=s.asset_id, locator=s.locator)
        for s in plan.segments if s.kind in {'action', 'dialogue'}
    )
    ordered_shots = [shot for scene in scenes_compiled for shot in scene.shots]
    gaps = uncovered_beats(expected_sources, [src for sh in ordered_shots for src in sh.sources])
    if gaps:
        issues.append('Source beats missing or out of order: ' + ', '.join(src.locator for src in gaps[:8]))
    defects = storyboard_dialogue_defects(expected_spoken_specs, ordered_shots, assets_by_key)
    if defects:
        issues.append(_dialogue_issue(defects))

    if issues and not allow_unresolved:
        raise HarnessValidationError(issues)
    if not scenes_compiled:
        raise HarnessValidationError(issues or ['No valid scenes/shots remained after validation.'])
    if issues and allow_unresolved:
        eff_note_loc = ui_locale or plan.content_locale
        notes.append(
            f"模型输出仍余 {len(issues)} 项未闭合结构/台词核验项（{_localize_harness_reason(issues, 'zh-CN')}），已如实保留原稿供核查修改，未做后台假文本伪造。"
            if eff_note_loc == 'zh-CN'
            else f"{len(issues)} verification item(s) remained unresolved ({_localize_harness_reason(issues, 'en-US')}); preserved draft as-is for creator review without silent text fabrication."
        )

    final_title = (
        (explicit_title or '').strip()
        or str(data.get('title') or '').strip()
        or plan.inferred_title
        or plan.stem_title
    )[:100]

    total_shots = sum(len(sc.shots) for sc in scenes_compiled)
    total_sec = round(sum(sh.durationMs for sc in scenes_compiled for sh in sc.shots) / 1000.0, 1)
    char_count = sum(1 for a in assets_by_key.values() if a.kind == 'character')
    scene_count = sum(1 for a in assets_by_key.values() if a.kind == 'scene')
    prop_count = sum(1 for a in assets_by_key.values() if a.kind == 'prop')

    raw_overview = str(data.get('overview') or '').strip()
    fallback_overview = (
        copy['overview_with_props'].format(
            scenes=len(scenes_compiled),
            shots=total_shots,
            seconds=total_sec,
            chars=char_count,
            scene_assets=scene_count,
            props=prop_count,
        )
        if prop_count
        else copy['overview_no_props'].format(
            scenes=len(scenes_compiled),
            shots=total_shots,
            seconds=total_sec,
            chars=char_count,
            scene_assets=scene_count,
        )
    )
    final_overview = raw_overview[:2000] if raw_overview else fallback_overview

    final_l3_segments: list[L3Segment] = []
    if parsed_l3_by_id:
        for seg_id, seg_obj in parsed_l3_by_id.items():
            final_l3_segments.append(
                seg_obj.model_copy(update={'shotIds': tuple(shot_ids_by_l3.get(seg_id, ()))})
            )
    else:
        updated_scenes_with_seg: list[Scene] = []
        for s_idx, sc_obj in enumerate(scenes_compiled, 1):
            sc_id = sc_obj.sceneId or f'{episode_id}-{s_idx}'
            seg_id = f'{sc_id}-seg1'
            ev_clean = sc_obj.title
            for cw in L3_FORBIDDEN_CAMERA_TERMS:
                ev_clean = ev_clean.replace(cw, '')
            locs = list(dict.fromkeys(src.locator for sh in sc_obj.shots for src in sh.sources))
            tagged_shots = tuple(sh.model_copy(update={'segmentId': seg_id}) for sh in sc_obj.shots)
            updated_scenes_with_seg.append(sc_obj.model_copy(update={'shots': tagged_shots}))
            final_l3_segments.append(
                L3Segment(
                    id=seg_id,
                    sceneId=sc_id,
                    sceneTitle=sc_obj.title,
                    function='setup' if plan.content_locale == 'en-US' else '铺垫',
                    event=ev_clean.strip() or sc_obj.title,
                    emotionCurve='起点→落点' if plan.content_locale == 'zh-CN' else 'Start -> End',
                    budgetSec=max(4.0, round(sum(sh.durationMs for sh in tagged_shots) / 1000.0, 1)),
                    sourceLocators=tuple(locs),
                    shotIds=tuple(sh.number for sh in tagged_shots),
                )
            )
        scenes_compiled = updated_scenes_with_seg

    resolved_target_ep_sec = (
        style.targetEpisodeDurationSec
        if style.targetEpisodeDurationSec is not None
        else (max(15, int(round(total_sec))) if plan.input_mode == 'structured_shot_list' else 90)
    )
    l1_const = build_l1_constitution(
        aspect_ratio=style.aspectRatio,
        style_preset=style.stylePreset,
        style_prompt=style.stylePrompt,
        min_clip_sec=min(style.minClipDurationMs, style.maxClipDurationMs) // 1000,
        max_clip_sec=style.maxClipDurationMs // 1000,
        max_reference_images=style.maxReferenceImages,
        target_episode_duration_sec=resolved_target_ep_sec,
        locale=plan.content_locale,
    )
    raw_motif_polarity = str(data.get('visualMotifPolarity') or '').strip()[:240] or None
    if raw_motif_polarity:
        l1_const = l1_const.model_copy(update={'visualMotifPolarity': raw_motif_polarity})
    filtered_assets, filtered_scenes = filter_structural_registry_props(
        tuple(assets_by_key.values()),
        tuple(scenes_compiled),
    )

    storyboard = with_derived_timecodes(
        Storyboard(
            episodeId=episode_id,
            title=final_title,
            overview=final_overview,
            scenes=filtered_scenes,
            style=style,
            assets=filtered_assets,
            l1Constitution=l1_const,
            l3Segments=tuple(final_l3_segments),
            expectedBeatSources=expected_sources,
            expectedSpokenLines=expected_spoken_specs,
            visualMotifPolarity=raw_motif_polarity,
        )
    )
    if plan.input_mode != 'structured_shot_list':
        shots = [sh for scene in storyboard.scenes for sh in scene.shots]
        direct = any(sh.beatGroupId or sh.clipSceneBlocking or sh.clipAudioDirection for sh in shots)
        long_turn = any(
            cjk > 32 or words > 20
            for cjk, words in (count_spoken_units(sh.dialogueSpec.line if sh.dialogueSpec else sh.dialogue or '') for sh in shots)
        )
        if direct or long_turn or style.maxClipDurationMs < 10000 or any(map(is_silent_reaction, shots)):
            storyboard, _ = auto_optimize_storyboard_timing(
                storyboard,
                enforce_limits_only=direct or not long_turn,
                max_dialogue_subshot_ms=6500,
            )
        if direct:
            storyboard = scope_directed_openings(storyboard)
    all_shots = [sh for sc in storyboard.scenes for sh in sc.shots]
    eff_keys = [effective_shot_key(sh, i) for i, sh in enumerate(all_shots, 1)]
    if len(set(eff_keys)) != len(eff_keys):
        raise HarnessValidationError(['Duplicate effective shotKey detected across shots.'])

    return storyboard, notes, issues


_MAX_TOKENS_CTX_OVERFLOW_RE = re.compile(
    r'maximum context length is\s+(\d+)\s+tokens.*?(?:messages|input|prompt)[^\d]{0,48}(\d+)\s+tokens',
    re.IGNORECASE | re.DOTALL,
)
_MAX_TOKENS_BOUND_RE = re.compile(
    r'(?:max_tokens|max_completion_tokens|max_output_tokens)[^\n]{0,140}?'
    r'(?:\[\s*\d+\s*,\s*(\d+)\s*\]|<=\s*(\d+)|less than or equal to\s*(\d+)|'
    r'at most\s*(\d+)|maximum[^\d]{0,28}(\d+)|exceed[s]?\s*(\d+))',
    re.IGNORECASE,
)


def _resolve_drama_output_max_tokens(config: dict) -> int:
    """Pull output token ceiling to the model's real maximum (16k-32k+), ignoring small chat defaults."""
    provider_cap = structured_output_max_tokens(config, 'off')
    explicit_cfg_max = config.get('maxOutputTokens') or config.get('maxTokens')
    cfg_ceiling = (
        int(explicit_cfg_max)
        if isinstance(explicit_cfg_max, int) and not isinstance(explicit_cfg_max, bool) and explicit_cfg_max >= 16384
        else 0
    )
    if deepseek_flash_chat(config):
        return max(32768, provider_cap, cfg_ceiling)
    if official_minimax_flash_chat(config):
        return max(16384, cfg_ceiling)
    return min(65536, max(16384, provider_cap, cfg_ceiling))


def _parse_max_tokens_cap_from_error_body(raw_body: str, attempted_budget: int) -> int | None:
    """Extract an explicit provider token cap from an HTTP 400/422 JSON error message if present."""
    if not raw_body:
        return None
    text = raw_body[:8192]
    m_ctx = _MAX_TOKENS_CTX_OVERFLOW_RE.search(text)
    if m_ctx:
        ctx_limit = int(m_ctx.group(1))
        prompt_used = int(m_ctx.group(2))
        avail = ctx_limit - prompt_used - 256
        if 512 <= avail < attempted_budget:
            return avail
    m_bound = _MAX_TOKENS_BOUND_RE.search(text)
    if m_bound:
        for grp in m_bound.groups():
            if grp:
                cap = int(grp)
                if 512 <= cap < attempted_budget:
                    return cap
    return None


def _next_clamped_max_tokens(attempted_budget: int, parsed_cap: int | None = None) -> int | None:
    if parsed_cap is not None and 512 <= parsed_cap < attempted_budget:
        return parsed_cap
    for step in (16384, 8192, 4096):
        if step < attempted_budget:
            return step
    return None


def _looks_like_token_limit_400(raw_body: str, attempted_budget: int) -> bool:
    lower = (raw_body or '').lower()
    if any(
        kw in lower
        for kw in (
            'max_tokens',
            'max_completion_tokens',
            'max_output_tokens',
            'context_length',
            'maximum context length',
            'output_tokens',
            'valid range',
        )
    ):
        return True
    return attempted_budget > 8192 and ('invalid' in lower or 'parameter' in lower or not lower.strip())


async def _invoke_chat_completion_with_meta(
    config: dict,
    messages: tuple[dict[str, str], ...],
    *,
    llm_complete: Callable[[dict, ChatRequest], Any] | None = None,
    initial_budget: int | None = None,
) -> tuple[str, str]:
    """Invoke non-streaming completion with auto max_tokens clamping; returns `(content, finish_reason)`."""
    budget = initial_budget or _resolve_drama_output_max_tokens(config)
    if llm_complete is not None:
        chat_req = ChatRequest(
            messages=messages,
            max_tokens=budget,
            json_object=True,
            thinking=False,
        )
        res = llm_complete(config, chat_req)
        out = (await res) if asyncio.iscoroutine(res) else str(res)
        return out, 'stop'

    if config.get('connectionType') == 'harness':
        combined_prompt = '\n\n'.join(f"[{m['role'].upper()}]\n{m['content']}" for m in messages)
        out = await gateway().generate_with_harness(
            config,
            combined_prompt,
            thinking='low',
            max_tokens=budget,
            before_dispatch=lambda: asyncio.sleep(0),
        )
        return out, 'stop'

    chunks: list[str] = []
    finish_reason = 'stop'
    async for ev in _stream_chat_completion(config, messages, initial_budget=budget):
        if ev.get('type') == 'delta':
            txt = ev.get('text')
            if isinstance(txt, str) and txt:
                chunks.append(txt)
        elif ev.get('type') == 'truncated':
            finish_reason = 'length'
    return ''.join(chunks).strip(), finish_reason


async def _invoke_chat_completion(
    config: dict,
    messages: tuple[dict[str, str], ...],
    *,
    llm_complete: Callable[[dict, ChatRequest], Any] | None = None,
) -> str:
    text, _ = await _invoke_chat_completion_with_meta(
        config,
        messages,
        llm_complete=llm_complete,
    )
    return text


def run_llm_storyboard_harness(
    plan: AnchoredScriptPlan,
    *,
    config: dict,
    explicit_title: str | None,
    style: DramaStyleSpec,
    parse_mode: StoryboardParseMode,
    locale: str | None,
    rule_fallback_fn: Callable[[], Storyboard],
    llm_complete: Callable[[dict, ChatRequest], Any] | None = None,
) -> tuple[Storyboard, StoryboardBreakdownMeta]:
    """Execute Stage 2 + Stage 3 (using multi-pass L2+L3 -> batched L4 for full scripts) and return `(Storyboard, StoryboardBreakdownMeta)`."""
    if _should_use_multipass_breakdown(plan, llm_stream=None, llm_complete=llm_complete):
        async def _collect_multipass() -> tuple[Storyboard, StoryboardBreakdownMeta]:
            result_sb: Storyboard | None = None
            result_meta: StoryboardBreakdownMeta | None = None
            async for ev in stream_llm_storyboard_harness(
                plan,
                config=config,
                explicit_title=explicit_title,
                style=style,
                parse_mode=parse_mode,
                locale=locale,
                rule_fallback_fn=rule_fallback_fn,
                llm_complete=llm_complete,
            ):
                if ev.get('type') == '_harness_done':
                    result_sb = ev['storyboard']
                    result_meta = ev['breakdownMeta']
            assert result_sb is not None and result_meta is not None
            return result_sb, result_meta

        return asyncio.run(_collect_multipass())

    ui_loc = normalize_drama_locale(locale) or plan.content_locale
    model_name = str(config.get('modelId') or config.get('name') or 'LLM')
    raw_cfg_id = config.get('id')
    cfg_uuid: UUID | None = None
    if raw_cfg_id:
        try:
            cfg_uuid = UUID(str(raw_cfg_id))
        except ValueError:
            cfg_uuid = None

    repair_feedback: tuple[str, str] | None = None
    repair_attempts = 0
    last_error_summary = ''

    for attempt in range(2):
        messages = build_director_messages(
            plan,
            explicit_title=explicit_title,
            style=style,
            repair_feedback=repair_feedback,
        )
        try:
            raw_reply = asyncio.run(
                _invoke_chat_completion(config, messages, llm_complete=llm_complete)
            )
        except Exception as exc:
            last_error_summary = _localize_harness_reason(str(exc).strip() or type(exc).__name__, ui_loc)
            if parse_mode == 'llm':
                _raise_or_wrap_llm_failure(
                    exc,
                    model_name=model_name,
                    reason=last_error_summary,
                    ui_loc=ui_loc,
                    default_status=502,
                )
            fallback_plan = rule_fallback_fn()
            note = (
                f'AI 导演模型（{model_name}）暂不可用，已自动回退为确定性规则拆镜：{last_error_summary[:160]}'
                if ui_loc == 'zh-CN'
                else f'AI director model ({model_name}) was unavailable; fell back to deterministic rule breakdown: {last_error_summary[:160]}'
            )
            return fallback_plan, StoryboardBreakdownMeta(
                engine='rule_fallback',
                modelConfigId=cfg_uuid,
                modelName=model_name,
                harnessValidated=True,
                repairAttempts=repair_attempts,
                notes=(note,),
            )

        try:
            storyboard, validation_notes, unresolved_issues = _compile_llm_storyboard_with_diagnostics(
                raw_reply,
                plan,
                explicit_title=explicit_title,
                style=style,
                allow_unresolved=(attempt == 1),
                ui_locale=ui_loc,
            )
            is_verified = len(unresolved_issues) == 0
            timing_warnings = check_storyboard_dialogue_timing(storyboard)
            summary_notes = list(validation_notes)
            if repair_attempts > 0 and is_verified:
                summary_notes.insert(
                    0,
                    'Harness 自动完成 1 轮连戏与溯源结构修复并通过全部校验。'
                    if ui_loc == 'zh-CN'
                    else 'Harness completed 1 auto-repair pass and verified all continuity and provenance checks.',
                )
            if timing_warnings:
                summary_notes.append(
                    f'检测到 {len(timing_warnings)} 处台词预计朗读时长超过镜头设定时长。'
                    if ui_loc == 'zh-CN'
                    else f'Detected {len(timing_warnings)} shot(s) whose spoken dialogue exceeds the allotted shot duration.'
                )
            return storyboard, StoryboardBreakdownMeta(
                engine='llm',
                modelConfigId=cfg_uuid,
                modelName=model_name,
                harnessValidated=is_verified,
                repairAttempts=repair_attempts,
                notes=tuple(summary_notes),
            )
        except (HarnessValidationError, ValueError) as val_err:
            issue_lines = (
                val_err.issues
                if isinstance(val_err, HarnessValidationError)
                else [str(val_err)]
            )
            formatted_issues = '\n'.join(f'{i}. {msg}' for i, msg in enumerate(issue_lines, 1))
            last_error_summary = _localize_harness_reason(issue_lines, ui_loc)
            if attempt == 0:
                repair_attempts = 1
                repair_feedback = (raw_reply, formatted_issues)
                continue

    if parse_mode == 'llm':
        raise _storyboard_llm_failed_error(
            model_name,
            last_error_summary,
            ui_loc=ui_loc,
            status=422,
            default_reason_en='validation failed',
            default_reason_zh='结构核验未通过',
        )

    fallback_plan = rule_fallback_fn()
    fallback_note = (
        f'AI 导演模型（{model_name}）输出经 1 轮自修复后仍未通过校验，已自动回退为规则拆镜：{last_error_summary[:160]}'
        if ui_loc == 'zh-CN'
        else f'AI director model ({model_name}) failed verification after 1 auto-repair pass; fell back to rule breakdown: {last_error_summary[:160]}'
    )
    return fallback_plan, StoryboardBreakdownMeta(
        engine='rule_fallback',
        modelConfigId=cfg_uuid,
        modelName=model_name,
        harnessValidated=True,
        repairAttempts=repair_attempts,
        notes=(fallback_note,),
    )


def _build_drama_chat_payload(config: dict, messages: tuple[dict[str, str], ...], budget: int) -> dict[str, Any]:
    payload = chat_payload(config, list(messages), 'off', max_tokens=budget)
    if official_minimax_flash_chat(config):
        payload.pop('max_tokens', None)
        payload['max_completion_tokens'] = budget
        payload['reasoning_effort'] = 'low'
        payload['reasoning_split'] = True
    if config.get('connectionType') == 'self_hosted':
        model = str(config.get('modelId') or '')
        if model.startswith('Qwen'):
            payload['chat_template_kwargs'] = {'enable_thinking': False}
    return payload


async def _stream_provider_sse_with_auto_clamp(
    config: dict,
    messages: tuple[dict[str, str], ...],
    *,
    initial_budget: int | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Stream Chat Completions SSE with automatic HTTP 400 `max_tokens` clamping and non-fatal `length` truncation."""
    active_budget = initial_budget or _resolve_drama_output_max_tokens(config)
    url = bailian.compatible_api_base(config['url']).rstrip('/') + '/chat/completions'
    secrets = (config.get('apiKey', ''),)
    headers = (
        {'Authorization': f"Bearer {config['apiKey']}"}
        if config.get('apiKey') and config.get('authMode') != 'none'
        else {}
    )

    for _clamp_round in range(4):
        payload = _build_drama_chat_payload(config, messages, active_budget)
        try:
            async with httpx.AsyncClient(
                event_hooks=MODEL_HTTP_HOOKS,
                transport=transport,
                trust_env=trust_environment(config['url'], config=config),
                timeout=httpx.Timeout(150, connect=15),
                follow_redirects=False,
            ) as client:
                async with client.stream('POST', url, headers=headers, json=payload) as response:
                    if response.status_code != 200:
                        if response.status_code in {400, 422} and active_budget > 4096:
                            err_bytes = bytearray()
                            async for chunk in response.aiter_bytes():
                                err_bytes.extend(chunk[:max(0, 65536 - len(err_bytes))])
                                if len(err_bytes) >= 65536:
                                    break
                            raw_err_text = err_bytes.decode('utf-8', errors='replace')
                            parsed_cap = _parse_max_tokens_cap_from_error_body(raw_err_text, active_budget)
                            if parsed_cap is not None or _looks_like_token_limit_400(raw_err_text, active_budget):
                                next_budget = _next_clamped_max_tokens(active_budget, parsed_cap)
                                if next_budget is not None and next_budget < active_budget:
                                    logger.info(
                                        'drama.max_tokens_clamped model=%s from=%d to=%d',
                                        config.get('modelId'),
                                        active_budget,
                                        next_budget,
                                    )
                                    active_budget = next_budget
                                    continue
                            try:
                                err_json = json.loads(err_bytes)
                            except (ValueError, UnicodeError):
                                err_json = None
                            raise provider_failure(
                                err_json,
                                stage='submit',
                                headers=response.headers,
                                http_status=response.status_code,
                                secrets=secrets,
                            )
                        await checked(response, stage='submit', secrets=secrets)

                    finished = False
                    thinking_sent = False
                    content_chars = 0
                    async for line in response.aiter_lines():
                        if not line.startswith('data:'):
                            continue
                        data = line[5:].strip()
                        if data == '[DONE]':
                            finished = True
                            break
                        if not data or not data.startswith('{'):
                            continue
                        value = json.loads(data)
                        if value.get('error'):
                            raise provider_failure(
                                value,
                                stage='submit',
                                headers=response.headers,
                                http_status=response.status_code,
                                secrets=secrets,
                            )
                        choices = value.get('choices') or []
                        if not choices:
                            continue
                        choice = choices[0]
                        delta = choice.get('delta') or {}
                        reasoning_piece = delta.get('reasoning_content')
                        if isinstance(reasoning_piece, str) and reasoning_piece and not thinking_sent:
                            thinking_sent = True
                            yield {'type': 'thinking'}
                        text_piece = delta.get('content')
                        if isinstance(text_piece, str) and text_piece:
                            content_chars += len(text_piece)
                            yield {'type': 'delta', 'text': text_piece}
                        reason = choice.get('finish_reason')
                        if reason:
                            finished = True
                            if reason == 'length':
                                logger.warning(
                                    'drama.stream_length_truncated model=%s max_tokens=%d content_chars=%d',
                                    config.get('modelId'),
                                    active_budget,
                                    content_chars,
                                )
                                if content_chars == 0 and thinking_sent:
                                    raise ProjectError(
                                        contract_text('chat_thinking_length_limit'),
                                        502,
                                        code='chat_thinking_length_limit',
                                    )
                                yield {'type': 'truncated', 'finishReason': 'length', 'budget': active_budget}
                            elif reason == 'content_filter':
                                raise ProjectError(
                                    contract_text('chat_content_filtered'),
                                    502,
                                    code='chat_content_filtered',
                                )
                            elif reason != 'stop':
                                yield {'type': 'truncated', 'finishReason': str(reason), 'budget': active_budget}
                    if not finished and content_chars == 0:
                        raise ProjectError(
                            contract_text('chat_stream_incomplete'),
                            502,
                            code='chat_stream_incomplete',
                        )
                    return
        except httpx.TimeoutException:
            raise transport_failure('submit', timeout=True) from None
        except httpx.HTTPError:
            raise transport_failure('submit', status=502) from None
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ProjectError(
                contract_text('chat_stream_invalid_payload'),
                502,
                code='chat_stream_invalid_payload',
            ) from None


async def _stream_chat_completion(
    config: dict,
    messages: tuple[dict[str, str], ...],
    *,
    llm_stream: Callable[[dict, ChatRequest], Any] | None = None,
    llm_complete: Callable[[dict, ChatRequest], Any] | None = None,
    initial_budget: int | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Yield `{'type': 'thinking'}`, `{'type': 'delta', 'text': ...}`, or `{'type': 'truncated'}` events."""
    budget = initial_budget or _resolve_drama_output_max_tokens(config)
    chat_req = ChatRequest(
        messages=messages,
        max_tokens=budget,
        json_object=True,
        thinking=False,
    )

    if llm_stream is not None:
        emitted_any = False
        try:
            stream_obj = llm_stream(config, chat_req)
            if hasattr(stream_obj, '__aiter__'):
                async for piece in stream_obj:
                    if isinstance(piece, dict):
                        if piece.get('text'):
                            emitted_any = True
                        yield piece
                    elif isinstance(piece, str) and piece:
                        emitted_any = True
                        yield {'type': 'delta', 'text': piece}
            else:
                for piece in stream_obj:  # type: ignore[union-attr]
                    if isinstance(piece, dict):
                        if piece.get('text'):
                            emitted_any = True
                        yield piece
                    elif isinstance(piece, str) and piece:
                        emitted_any = True
                        yield {'type': 'delta', 'text': piece}
        except ProjectError as exc:
            if exc.code == 'chat_output_length_limit' and emitted_any:
                yield {'type': 'truncated', 'finishReason': 'length', 'budget': budget}
                return
            raise
        return

    if llm_complete is not None or config.get('connectionType') == 'harness':
        full_text = await _invoke_chat_completion(config, messages, llm_complete=llm_complete)
        if full_text:
            yield {'type': 'delta', 'text': full_text}
        return

    async for ev in _stream_provider_sse_with_auto_clamp(config, messages, initial_budget=budget):
        yield ev


def _should_use_multipass_breakdown(
    plan: AnchoredScriptPlan,
    *,
    llm_stream: Callable[[dict, ChatRequest], Any] | None = None,
    llm_complete: Callable[[dict, ChatRequest], Any] | None = None,
) -> bool:
    """Use layered `L2+L3 -> batched L4` breakdown for all real screenplay LLM runs and multi-scene/medium+ scripts."""
    if plan.input_mode != 'narrative_screenplay':
        return False
    if llm_stream is None and llm_complete is None:
        return True
    return (
        len(plan.expected_scene_headings) >= 2
        or len(plan.segments) > 12
        or len(plan.expected_dialogues) > 5
    )


def build_l2_l3_messages(
    plan: AnchoredScriptPlan,
    *,
    explicit_title: str | None,
    style: DramaStyleSpec,
) -> tuple[dict[str, str], ...]:
    """Delegate Pass 1 (L2 + L3) Director Skill prompt construction to `drama_director_skill.py`."""
    return build_skill_l2_l3_messages(plan, explicit_title=explicit_title, style=style)


@dataclass(frozen=True)
class _PlannedSceneGroup:
    scene_id: str
    scene_title: str
    segments: tuple[SourceSegment, ...]


@dataclass(frozen=True)
class _PlannedL4Batch:
    batch_index: int
    scene_id: str
    scene_title: str
    l3_segments: tuple[dict[str, Any], ...]
    source_segments: tuple[SourceSegment, ...]
    target_shot_min: int
    target_shot_max: int


def _partition_plan_by_scene_headings(plan: AnchoredScriptPlan, episode_id: str) -> list[_PlannedSceneGroup]:
    copy = DRAMA_CREATION_COPY[plan.content_locale]
    groups: list[tuple[str, str, list[SourceSegment]]] = []
    orphan_prefix: list[SourceSegment] = []

    for seg in plan.segments:
        if seg.kind == 'scene_heading':
            sc_num = len(groups) + 1
            m_explicit = re.search(r'(\d+\s*-\s*\d+)', seg.text)
            sc_id = re.sub(r'\s+', '', m_explicit.group(1)) if m_explicit else f'{episode_id}-{sc_num}'
            used_ids = {g[0] for g in groups}
            while sc_id in used_ids:
                sc_num += 1
                sc_id = f'{episode_id}-{sc_num}'
            groups.append((sc_id, seg.text, [seg]))
        elif groups:
            groups[-1][2].append(seg)
        else:
            orphan_prefix.append(seg)

    if not groups:
        default_title = plan.expected_scene_headings[0] if plan.expected_scene_headings else copy['default_scene_title']
        return [_PlannedSceneGroup(scene_id=f'{episode_id}-1', scene_title=default_title, segments=plan.segments)]

    if orphan_prefix:
        first_id, first_title, first_segs = groups[0]
        groups[0] = (first_id, first_title, [*orphan_prefix, *first_segs])

    return [
        _PlannedSceneGroup(scene_id=sid, scene_title=stitle, segments=tuple(slist))
        for sid, stitle, slist in groups
    ]


def _sanitize_zero_camera_event(text: str, fallback: str) -> str:
    cleaned = (text or '').strip()
    for term in L3_FORBIDDEN_CAMERA_TERMS:
        cleaned = re.sub(re.escape(term), '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\s{2,}', ' ', cleaned).strip(' ，,、;；·-')
    return cleaned[:300] or fallback[:300]


def _salvage_pass1_l2_l3(raw_text: str, plan: AnchoredScriptPlan, style: DramaStyleSpec, explicit_title: str | None) -> dict[str, Any]:
    """Parse or salvage L2 assets & L3 segments from Pass 1 output, guaranteeing 100% scene & segment closure."""
    parsed: dict[str, Any] = {}
    try:
        parsed = _extract_json_object(raw_text)
    except HarnessValidationError:
        cleaned = _OPEN_FENCE_PREFIX_RE.sub('', _THINK_BLOCK_RE.sub('', raw_text or ''))
        root_b = cleaned.find('{')
        if root_b >= 0:
            tf = _scan_object_fields(cleaned, root_b)
            if 'assets' in tf and tf['assets'][0] == 'array':
                parsed['assets'], _, _ = _extract_array_objects(cleaned, tf['assets'][1] + 1)
            if 'l3Segments' in tf and tf['l3Segments'][0] == 'array':
                parsed['l3Segments'], _, _ = _extract_array_objects(cleaned, tf['l3Segments'][1] + 1)

    episode_id = str(parsed.get('episodeId') or '1').strip()[:24] or '1'
    title = (
        (explicit_title or '').strip()
        or str(parsed.get('title') or '').strip()
        or plan.inferred_title
        or plan.stem_title
    )[:100]
    overview = str(parsed.get('overview') or '').strip()[:1500]
    copy = DRAMA_CREATION_COPY[plan.content_locale]

    raw_assets = _expand_raw_l2_asset_items(parsed.get('assets') if isinstance(parsed.get('assets'), list) else ())
    normalized_assets: list[dict[str, Any]] = []
    seen_norm_by_kind: dict[tuple[str, str], dict[str, Any]] = {}
    used_keys: set[str] = set()
    kind_counters = {'character': 0, 'scene': 0, 'prop': 0}

    def add_norm_asset(item: dict[str, Any]) -> None:
        raw_k = str(item.get('kind') or 'character').strip().lower()
        if raw_k == 'location':
            raw_k = 'scene'
        if raw_k not in {'character', 'scene', 'prop'}:
            return
        nm = _strip_parenthetical_annotations(str(item.get('name') or '')).strip()
        if raw_k == 'scene':
            nm = clean_visual_entity_name(nm, kind='scene') or nm
        if not nm:
            return
        if raw_k == 'character' and _SOUND_SOURCE_RE.match(nm):
            return
        norm_nm = _normalize_name(nm)
        if raw_k == 'character':
            for (ekind, _), existing_item in list(seen_norm_by_kind.items()):
                if ekind != 'character':
                    continue
                enm = str(existing_item['name'])
                enm_prefix = re.split(r'[·・]', enm, maxsplit=1)[0].strip()
                nm_prefix = re.split(r'[·・]', nm, maxsplit=1)[0].strip()
                bare_nm = nm.rstrip('们')
                bare_enm = enm.rstrip('们')
                is_guard_variant = (
                    len(bare_nm) >= 2
                    and len(bare_enm) >= 2
                    and (
                        bare_nm == bare_enm
                        or (
                            (bare_nm.endswith(bare_enm) or bare_enm.endswith(bare_nm))
                            and bool(re.match(r'^[\d一二三四五六七八九十百两几多群众]+', bare_nm if len(bare_nm) > len(bare_enm) else bare_enm))
                        )
                    )
                )
                if (
                    norm_nm == _normalize_name(enm)
                    or (len(nm) >= 2 and '·' not in nm and enm_prefix == nm)
                    or (len(enm) >= 2 and '·' not in enm and nm_prefix == enm)
                    or is_guard_variant
                ):
                    return
        elif (raw_k, norm_nm) in seen_norm_by_kind:
            return

        kind_counters[raw_k] += 1
        prefix = 'char' if raw_k == 'character' else raw_k
        raw_pref_key = str(item.get('key') or '').strip().lstrip('@')
        pref_key = (
            raw_pref_key
            if re.fullmatch(r'[A-Za-z0-9_\-]{1,48}', raw_pref_key)
            else strip_at_prefix(raw_pref_key)
        )
        if not pref_key or pref_key in used_keys or not re.fullmatch(r'[A-Za-z0-9_\-]{1,48}', pref_key):
            pref_key = f'{prefix}_{kind_counters[raw_k]:02d}'
            while pref_key in used_keys:
                kind_counters[raw_k] += 1
                pref_key = f'{prefix}_{kind_counters[raw_k]:02d}'
        used_keys.add(pref_key)

        default_anchor = (
            copy['char_consistency_suffix'].format(name=nm)
            if raw_k == 'character'
            else copy['scene_consistency_suffix'].format(name=nm)
            if raw_k == 'scene'
            else copy['prop_consistency_suffix'].format(name=nm)
        )
        variants = item.get('stateVariants')
        initial = variants.get('initial') if raw_k == 'prop' and isinstance(variants, dict) else None
        anchor_txt = str(item.get('anchor') or item.get('description') or (
            initial if isinstance(initial, str) else None
        ) or default_anchor).strip() or default_anchor
        clean_obj: dict[str, Any] = {
            'key': pref_key,
            'kind': raw_k,
            'name': nm,
            'anchor': anchor_txt,
            'description': anchor_txt,
            'preset': item.get('preset') if item.get('preset') in {'three-view', 'four-view', 'none'} else ('three-view' if raw_k == 'character' else 'none'),
        }
        for opt_field in (
            'baseOutfit',
            'stateOutfits',
            'externalizedTraits',
            'voiceProfile',
            'voicePrompt',
            'spatialTopology',
            'timeStates',
            'ownerRef',
            'appearingScenes',
            'stateVariants',
            'isPlotCritical',
            'isEnsemble',
            'baseStateLabel',
            'stateEffectiveShots',
            'visualForbidden',
        ):
            if item.get(opt_field) not in (None, '', [], {}, False):
                clean_obj[opt_field] = item[opt_field]
        normalized_assets.append(clean_obj)
        if norm_nm:
            seen_norm_by_kind[(raw_k, norm_nm)] = clean_obj

    for raw_a in raw_assets:
        if isinstance(raw_a, dict):
            add_norm_asset(raw_a)

    for hint_name, hint_bio in plan.character_hints.items():
        add_norm_asset({'kind': 'character', 'name': hint_name, 'anchor': hint_bio})
    for exp_dlg in plan.expected_dialogues:
        if exp_dlg.speaker:
            add_norm_asset({'kind': 'character', 'name': exp_dlg.speaker})

    scene_groups = _partition_plan_by_scene_headings(plan, episode_id)
    for sc_grp in scene_groups:
        heading = _normalize_name(sc_grp.scene_title)
        if any(a['kind'] == 'scene' and _normalize_name(a['name']) in heading for a in normalized_assets):
            continue
        loc_guess = re.sub(
            r'^(?:第\s*[0-9一二三四五六七八九十百]+\s*场|场(?:次)?\s*[0-9\-]+|Scene\s+\d+)\s*(?:(?:内景|外景|内/外|内外|内|外|日景|夜景|日|夜|晨|昏|清晨|傍晚|深夜|INT\.?|EXT\.?)[\s·\-—:：]*)+',
            '',
            sc_grp.scene_title,
            flags=re.IGNORECASE,
        ).strip() or sc_grp.scene_title
        add_norm_asset({'kind': 'scene', 'name': loc_guess, 'anchor': sc_grp.scene_title})

    raw_l3_list = parsed.get('l3Segments') if isinstance(parsed.get('l3Segments'), list) else []
    valid_funcs = {
        '钩子', '铺垫', '冲突', '升级', '反转', '收尾钩',
        'hook', 'setup', 'conflict', 'escalation', 'reversal', 'cliffhanger',
    }
    closed_l3: list[dict[str, Any]] = []

    for sc_grp in scene_groups:
        sc_seg_ids = [s.segment_id for s in sc_grp.segments]
        sc_seg_set = set(sc_seg_ids)
        matched_raw: list[tuple[int, dict[str, Any], list[str]]] = []
        claimed_in_scene: set[str] = set()
        for r_seg in raw_l3_list:
            if not isinstance(r_seg, dict):
                continue
            cand_sids = [
                str(x).strip()
                for x in (r_seg.get('segmentIds') or ())
                if str(x).strip() in sc_seg_set and str(x).strip() not in claimed_in_scene
            ]
            if not cand_sids:
                continue
            claimed_in_scene.update(cand_sids)
            first_pos = min(sc_seg_ids.index(x) for x in cand_sids)
            matched_raw.append((first_pos, r_seg, cand_sids))

        matched_raw.sort(key=lambda t: t[0])

        if not matched_raw:
            content_segs = [s for s in sc_grp.segments if s.kind not in {'title', 'meta', 'scene_heading'}] or list(sc_grp.segments)
            chunk_size = 8
            chunks = [content_segs[i:i + chunk_size] for i in range(0, len(content_segs), chunk_size)] or [list(sc_grp.segments)]
            for c_idx, c_segs in enumerate(chunks, 1):
                c_sids = [s.segment_id for s in c_segs]
                if c_idx == 1 and sc_grp.segments[0].segment_id not in c_sids:
                    c_sids.insert(0, sc_grp.segments[0].segment_id)
                first_story_line = next((s.text.lstrip('△▲').strip() for s in c_segs if s.kind in {'action', 'dialogue'}), sc_grp.scene_title)
                ev_clean = _sanitize_zero_camera_event(first_story_line[:72], sc_grp.scene_title)
                closed_l3.append(
                    {
                        'id': f'{sc_grp.scene_id}-seg{c_idx}',
                        'sceneId': sc_grp.scene_id,
                        'sceneTitle': sc_grp.scene_title,
                        'function': 'setup' if plan.content_locale == 'en-US' else '铺垫',
                        'event': ev_clean,
                        'emotionCurve': '起势→推进' if plan.content_locale == 'zh-CN' else 'Start -> End',
                        'budgetSec': max(6.0, round(len(c_segs) * 2.8, 1)),
                        'segmentIds': c_sids,
                    }
                )
        else:
            unclaimed = [sid for sid in sc_seg_ids if sid not in claimed_in_scene]
            for u_sid in unclaimed:
                u_pos = sc_seg_ids.index(u_sid)
                best_idx = min(
                    range(len(matched_raw)),
                    key=lambda k: min(abs(sc_seg_ids.index(existing_sid) - u_pos) for existing_sid in matched_raw[k][2]),
                )
                matched_raw[best_idx][2].append(u_sid)

            for seg_local_idx, (_, r_seg, sids_list) in enumerate(matched_raw, 1):
                sids_sorted = sorted(set(sids_list), key=sc_seg_ids.index)
                fn_raw = str(r_seg.get('function') or '').strip()
                fn_val = fn_raw if fn_raw in valid_funcs else ('setup' if plan.content_locale == 'en-US' else '铺垫')
                ev_clean = _sanitize_zero_camera_event(str(r_seg.get('event') or ''), sc_grp.scene_title)
                try:
                    b_sec = max(4.0, min(120.0, float(r_seg.get('budgetSec') or 12.0)))
                except (TypeError, ValueError):
                    b_sec = 12.0
                raw_arch = str(r_seg.get('segmentArchetype') or '').strip().lower()
                arch_val = raw_arch if raw_arch in {'establish', 'clash', 'climax', 'suspense'} else None
                closed_l3.append(
                    {
                        'id': f'{sc_grp.scene_id}-seg{seg_local_idx}',
                        'sceneId': sc_grp.scene_id,
                        'sceneTitle': sc_grp.scene_title,
                        'function': fn_val,
                        **({'segmentArchetype': arch_val} if arch_val else {}),
                        'event': ev_clean,
                        'emotionCurve': str(r_seg.get('emotionCurve') or ('推进→转折' if plan.content_locale == 'zh-CN' else 'Build -> Turn')).strip()[:120],
                        'budgetSec': b_sec,
                        'segmentIds': sids_sorted,
                    }
                )

    deduped_assets: list[dict[str, Any]] = []
    seen_room_keys: dict[str, dict[str, Any]] = {}
    for asset_obj in normalized_assets:
        if asset_obj['kind'] == 'scene':
            stripped_room = re.sub(
                r'^(?:第\s*[0-9一二三四五六七八九十百]+\s*场|场(?:次)?\s*[0-9\-]+|Scene\s+\d+)\s*(?:(?:内景|外景|内/外|内外|内|外|日景|夜景|日|夜|晨|昏|清晨|傍晚|深夜|INT\.?|EXT\.?)[\s·\-—:：]*)+',
                '',
                str(asset_obj['name']),
                flags=re.IGNORECASE,
            ).strip()
            room_norm = _normalize_name(stripped_room or str(asset_obj['name']))
            if room_norm and room_norm in seen_room_keys:
                continue
            if room_norm:
                seen_room_keys[room_norm] = asset_obj
        deduped_assets.append(asset_obj)
    normalized_assets = deduped_assets

    visual_motif_polarity = str(parsed.get('visualMotifPolarity') or '').strip()[:240] or None
    return {
        'episodeId': episode_id,
        'title': title,
        'overview': overview,
        **({'visualMotifPolarity': visual_motif_polarity} if visual_motif_polarity else {}),
        'assets': normalized_assets,
        'l3Segments': closed_l3,
        'rawScenesFromPass1': parsed.get('scenes') if isinstance(parsed.get('scenes'), list) else None,
    }


def _plan_l4_batches(
    plan: AnchoredScriptPlan,
    l3_segments: list[dict[str, Any]],
) -> list[_PlannedL4Batch]:
    """Group L3 segments strictly at REAL screenplay scene boundaries (`1 complete scene = 1 Director Skill call`).

    NEVER slices inside a single scene (`场 X-Y`), eliminating intra-scene double-staging / rewind defects permanently.
    """
    scene_buckets: OrderedDict[str, tuple[str, list[dict[str, Any]], list[SourceSegment]]] = OrderedDict()
    for l3 in l3_segments:
        sc_id = str(l3['sceneId'])
        sc_title = str(l3['sceneTitle'])
        src_segs = [plan.segment_map[sid] for sid in l3['segmentIds'] if sid in plan.segment_map]
        if not src_segs:
            continue
        if sc_id not in scene_buckets:
            scene_buckets[sc_id] = (sc_title, [], [])
        scene_buckets[sc_id][1].append(l3)
        existing_sids = {s.segment_id for s in scene_buckets[sc_id][2]}
        for s in src_segs:
            if s.segment_id not in existing_sids:
                scene_buckets[sc_id][2].append(s)
                existing_sids.add(s.segment_id)

    batches: list[_PlannedL4Batch] = []
    order = {seg.segment_id: i for i, seg in enumerate(plan.segments)}
    for sc_id, (sc_title, sc_l3s, sc_srcs) in scene_buckets.items():
        sc_srcs.sort(key=lambda seg: order[seg.segment_id])
        dlg_cnt = sum(1 for s in sc_srcs if s.kind == 'dialogue')
        act_cnt = sum(1 for s in sc_srcs if s.kind in {'action', 'sound_cue'})
        est = max(2, math.ceil(dlg_cnt * 1.15 + act_cnt * 0.75))
        batches.append(
            _PlannedL4Batch(
                batch_index=len(batches) + 1,
                scene_id=sc_id,
                scene_title=sc_title,
                l3_segments=tuple(sc_l3s),
                source_segments=tuple(sc_srcs),
                target_shot_min=max(2, math.floor(est * 0.75)),
                target_shot_max=max(6, math.ceil(est * 1.35) + 2),
            )
        )
    return sorted(batches, key=lambda batch: order[batch.source_segments[0].segment_id])


def build_l4_batch_messages(
    *,
    plan: AnchoredScriptPlan,
    style: DramaStyleSpec,
    l2_assets: list[dict[str, Any]],
    scene_id: str,
    scene_title: str,
    l3_segments: tuple[dict[str, Any], ...],
    source_segments: tuple[SourceSegment, ...],
    next_shot_index: int,
    target_shot_min: int,
    target_shot_max: int,
    prev_shot_continuity: dict[str, Any] | None,
    active_overlay_text: str | None,
    continuation_note: str | None = None,
) -> tuple[dict[str, str], ...]:
    """Delegate Whole-Scene Director Skill prompt construction to `drama_director_skill.py`."""
    _ = (target_shot_min, target_shot_max)
    return build_skill_whole_scene_messages(
        plan=plan,
        style=style,
        l2_assets=l2_assets,
        scene_id=scene_id,
        scene_title=scene_title,
        l3_segments=l3_segments,
        source_segments=source_segments,
        next_shot_index=next_shot_index,
        prev_shot_continuity=prev_shot_continuity,
        active_overlay_text=active_overlay_text,
        continuation_note=continuation_note,
    )


def _dialogue_issue(defects: list[tuple[str, str, str]]) -> str:
    return 'Script dialogue coverage failed (check speaker, order and exact occurrence count): ' + '; '.join(
        f'{speaker} "{line[:80]}"' for _, speaker, line in defects[:8]
    )


def _find_uncovered_segments_after_batch(
    batch_source_segments: tuple[SourceSegment, ...],
    salvaged_shots: list[dict[str, Any]],
    *,
    was_truncated: bool,
) -> tuple[SourceSegment, ...]:
    """Resume only the truncated tail. Interior omissions require scene repair in place."""
    if not was_truncated:
        return ()
    cited = {sid for sh in salvaged_shots for sid in (sh.get('segmentIds') or ())}
    last = max((i for i, seg in enumerate(batch_source_segments) if seg.segment_id in cited), default=-1)
    return tuple(s for s in batch_source_segments[last + 1:] if s.kind not in {'title', 'meta', 'scene_heading'})


def _diagnose_scene_l4_output(
    scene_shots: list[dict[str, Any]],
    scene_source_segments: tuple[SourceSegment, ...],
    l2_assets: list[dict[str, Any]],
    *,
    valid_segment_ids: set[str] | None = None,
) -> list[str]:
    """General, script-agnostic single-scene structural, dialogue-coverage & no-duplication diagnostic check."""
    issues: list[str] = []
    def _declared_asset_key(raw_key: Any) -> str:
        rk = str(raw_key or '').strip().lstrip('@')
        return rk if re.fullmatch(r'[A-Za-z0-9_\-]{1,48}', rk) else strip_at_prefix(rk)

    known_keys = {_declared_asset_key(a.get('key')) for a in l2_assets if a.get('key')}
    known_norm_names = {_normalize_name(str(a.get('name') or '')) for a in l2_assets if a.get('name')}

    names = {_declared_asset_key(a['key']): a['name'] for a in l2_assets if a.get('key') and a.get('name')}
    kinds = {_declared_asset_key(a['key']): a.get('kind') for a in l2_assets if a.get('key')}
    turns = []
    for sh_orig in scene_shots:
        sh = _normalize_raw_shot_aliases(sh_orig)
        num = str(sh.get('number') or '?')
        prose = str(sh.get('shotProse') or '').strip()
        ff = str(sh.get('firstFrame') or '').strip()
        act = str(sh.get('actionAndLanding') or prose).strip()
        if not ff or ff != static_opening_frame(ff, prose) or (prose and ff == act):
            issues.append(f"Shot '{num}' is missing a non-empty `firstFrame` or `visualPrompt` (static composition only).")
        if not act:
            issues.append(f"Shot '{num}' is missing a non-empty `actionAndLanding`.")

        if valid_segment_ids is not None:
            raw_seg_ids = sh.get('segmentIds')
            if not isinstance(raw_seg_ids, list) or not raw_seg_ids:
                issues.append(f"Shot '{num}' must supply non-empty `segmentIds`.")
            else:
                bad_sids = [
                    str(sid).strip()
                    for sid in raw_seg_ids
                    if str(sid).strip() and str(sid).strip() not in valid_segment_ids
                ]
                if bad_sids:
                    issues.append(f"Shot '{num}' cited unknown/hallucinated `segmentIds` {bad_sids}.")

        env_raw = sh.get('environmentRef')
        env_tok = strip_at_prefix(
            str(env_raw.get('assetKey') if isinstance(env_raw, dict) else (env_raw or sh.get('sceneKey') or '')).strip(),
            known_keys,
        )
        if not env_tok:
            issues.append(f"Shot '{num}' is missing `environmentRef` (`@scene_xx`).")
        elif env_tok not in known_keys and _normalize_name(env_tok) not in known_norm_names:
            issues.append(f"Shot '{num}' references undefined scene key '{env_tok}'.")

        for ref_list_name in ('subjectRefs', 'counterpartRefs', 'propStateRefs'):
            for r_item in (sh.get(ref_list_name) if isinstance(sh.get(ref_list_name), list) else ()):
                r_tok = strip_at_prefix(
                    str(r_item.get('assetKey') if isinstance(r_item, dict) else r_item).strip(),
                    known_keys,
                )
                if r_tok and r_tok not in known_keys and _normalize_name(r_tok) not in known_norm_names:
                    issues.append(f"Shot '{num}' references undefined asset key '{r_tok}'.")

        try:
            moves = _prop_moves(sh)
        except HarnessValidationError as exc:
            issues.append(f"Shot '{num}' {exc}")
            moves = ()
        for transition in moves:
            if kinds.get(strip_at_prefix(transition.assetKey, known_keys)) != 'prop':
                issues.append(f"Shot '{num}' must use only registered props as propTransitions.assetKey.")
                continue
            holder = strip_at_prefix(transition.holderRef, known_keys)
            if (transition.location == 'held') != bool(holder) or (holder and kinds.get(holder) != 'character'):
                issues.append(f"Shot '{num}' needs a registered character as holderRef only for held props.")

        ds = sh.get('dialogueSpec') or sh.get('dialogue')
        if ds:
            if not isinstance(ds, dict):
                ds = {'line': str(ds)}
            ref = strip_at_prefix(
                str(ds.get('speakerRef') or sh.get('speakerKey') or ds.get('speakerLabel') or ''),
                known_keys,
            )
            turns.append((names.get(ref, ref), str(ds.get('line') or ''), ds.get('isContinuation') is True))

    gaps = uncovered_beats(
        [s.segment_id for s in scene_source_segments if s.kind in {'action', 'dialogue'}],
        [sid for shot in scene_shots for sid in (shot.get('segmentIds') or ())],
    )
    if gaps:
        issues.append('Source beats missing or out of order: ' + ', '.join(gaps[:8]))
    defects = dialogue_defects(
        [(s.speaker_hint, s.dialogue_hint or s.text) for s in scene_source_segments if s.kind == 'dialogue'],
        turns, list(names.values()),
    )
    if defects:
        issues.append(_dialogue_issue(defects))
    return issues


async def _repair_single_scene_via_llm(
    *,
    config: dict,
    plan: AnchoredScriptPlan,
    style: DramaStyleSpec,
    l2_assets: list[dict[str, Any]],
    scene_id: str,
    scene_title: str,
    l3_segments: tuple[dict[str, Any], ...],
    source_segments: tuple[SourceSegment, ...],
    current_shots: list[dict[str, Any]],
    diagnostic_issues: list[str],
    llm_stream: Callable[[dict, ChatRequest], Any] | None = None,
    llm_complete: Callable[[dict, ChatRequest], Any] | None = None,
) -> list[dict[str, Any]] | None:
    """Invoke at most 1 general whole-scene Skill repair pass feeding structured diagnostics for `scene_id` only."""
    messages = build_skill_scene_repair_messages(
        l3_segments=l3_segments,
        plan=plan,
        style=style,
        l2_assets=l2_assets,
        scene_id=scene_id,
        scene_title=scene_title,
        source_segments=source_segments,
        issues=diagnostic_issues,
        existing_shots=current_shots,
    )
    chunks: list[str] = []
    async for ev in _stream_chat_completion(
        config,
        messages,
        llm_stream=llm_stream,
        llm_complete=llm_complete,
    ):
        if ev.get('type') == 'delta' and ev.get('text'):
            chunks.append(str(ev['text']))
    raw_txt = ''.join(chunks).strip()
    if not raw_txt:
        return None
    parsed = _extract_json_object(raw_txt)
    repaired_shots = parsed.get('shots')
    if (not isinstance(repaired_shots, list) or not repaired_shots) and isinstance(parsed.get('clips'), list):
        repaired_shots = _flatten_clip_objects_to_shots(parsed['clips'], scene_id=scene_id, next_shot_index=1)
    if not isinstance(repaired_shots, list) or not repaired_shots:
        return None
    candidate = [_normalize_raw_shot_aliases(s) for s in repaired_shots if isinstance(s, dict)]
    if _diagnose_scene_l4_output(
        candidate,
        source_segments,
        l2_assets,
        valid_segment_ids={s.segment_id for s in plan.segments},
    ):
        return None
    return candidate


def _number_scene_shots(
    scene_id: str, shots: list[dict[str, Any]], assets: list[dict[str, Any]],
) -> None:
    """Renumber accepted shots and the selectors pointing to them together."""
    renamed: dict[str, str] = {}
    for idx, shot in enumerate(shots, 1):
        old = str(shot.get('number') or '').strip()
        shot['number'] = f'{scene_id}-{idx:02d}'
        if old.startswith(f'{scene_id}-'):
            renamed[old] = shot['number']
    if not any(old != new for old, new in renamed.items()):
        return

    def remap(selector: str) -> str:
        start, dots, end = selector.partition('..')
        base = start.removesuffix('+')
        return renamed.get(base, base) + start[len(base):] + dots + renamed.get(end, end)

    for asset in assets:
        for field in ('timeStates', 'stateOutfits', 'stateVariants', 'stateEffectiveShots'):
            states = asset.get(field)
            if isinstance(states, dict):
                asset[field] = {
                    remap(k): remap(v) if field == 'stateEffectiveShots' and isinstance(v, str) else v
                    for k, v in states.items()
                }
    for shot in shots:
        refs = [shot.get('environmentRef')]
        for field in ('subjectRefs', 'propStateRefs'):
            if isinstance(shot.get(field), list):
                refs.extend(shot[field])
        for ref in refs:
            if isinstance(ref, dict) and isinstance(ref.get('stateKey'), str):
                ref['stateKey'] = remap(ref['stateKey'])


async def _stream_multipass_storyboard_harness(
    plan: AnchoredScriptPlan,
    *,
    config: dict,
    explicit_title: str | None,
    style: DramaStyleSpec,
    parse_mode: StoryboardParseMode,
    locale: str | None,
    rule_fallback_fn: Callable[[], Storyboard],
    llm_stream: Callable[[dict, ChatRequest], Any] | None = None,
    llm_complete: Callable[[dict, ChatRequest], Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """True multi-pass streaming director breakdown (`Pass 1: L2+L3` -> `Pass 2..K: Batched L4` + truncation continuation)."""
    ui_loc = normalize_drama_locale(locale) or plan.content_locale
    model_name = str(config.get('modelId') or config.get('name') or 'LLM')
    raw_cfg_id = config.get('id')
    cfg_uuid: UUID | None = None
    if raw_cfg_id:
        try:
            cfg_uuid = UUID(str(raw_cfg_id))
        except ValueError:
            cfg_uuid = None

    total_segments = len(plan.segments)
    seg_index_by_id = {seg.segment_id: idx for idx, seg in enumerate(plan.segments, 1)}
    pass1_scanner = IncrementalStoryboardStreamScanner(plan, expand_raw_assets=_expand_raw_l2_asset_items)

    cumulative_chars = 0
    cumulative_tokens = 0
    continuation_rescues = 0
    pass_telemetry: list[str] = []

    try:
        t_p1 = time.monotonic()
        p1_messages = build_l2_l3_messages(plan, explicit_title=explicit_title, style=style)
        p1_chunks: list[str] = []
        p1_finish_reason = 'stop'
        last_emit_time = 0.0
        last_p1_scan_time = 0.0
        last_p1_scan_chars = 0
        last_p1_sig: tuple[str, int, int] = ('', -1, -1)

        async for chunk_ev in _stream_chat_completion(
            config,
            p1_messages,
            llm_stream=llm_stream,
            llm_complete=llm_complete,
        ):
            ev_t = chunk_ev.get('type')
            if ev_t == 'thinking':
                if last_p1_sig[0] != 'thinking':
                    last_p1_sig = ('thinking', 0, 0)
                    last_emit_time = time.monotonic()
                    yield {
                        'type': 'llm_delta',
                        'attempt': 1,
                        'currentPhase': 'thinking',
                        'receivedChars': cumulative_chars,
                        'receivedTokens': cumulative_tokens,
                        'totalSegments': total_segments,
                        'coveredSegmentIndex': 0,
                        'activeSegmentId': plan.segments[0].segment_id if plan.segments else None,
                        'latestAssets': [],
                        'latestL3Segments': [],
                        'latestShots': [],
                        'streamingPreview': None,
                    }
                continue
            if ev_t == 'truncated':
                p1_finish_reason = str(chunk_ev.get('finishReason') or 'length')
                continue

            piece = str(chunk_ev.get('text') or '')
            if not piece:
                continue
            p1_chunks.append(piece)
            cumulative_chars += len(piece)
            cumulative_tokens += 1 if len(piece) <= 12 else max(1, round(len(piece) / 3.2))

            now = time.monotonic()
            if (
                last_p1_scan_chars > 0
                and (cumulative_chars - last_p1_scan_chars) < _next_stream_scan_stride(last_p1_scan_chars)
            ):
                continue
            last_p1_scan_time = now
            last_p1_scan_chars = cumulative_chars
            scanned_p1 = pass1_scanner.scan(''.join(p1_chunks))
            sig_p1 = (
                str(scanned_p1['currentPhase']),
                len(scanned_p1['latestAssets']),
                len(scanned_p1['latestL3Segments']),
            )
            if sig_p1 != last_p1_sig or (now - last_emit_time) >= 0.07:
                last_p1_sig = sig_p1
                last_emit_time = now
                yield {
                    'type': 'llm_delta',
                    'attempt': 1,
                    'currentPhase': (
                        scanned_p1['currentPhase']
                        if scanned_p1['currentPhase'] in {'thinking', 'initializing', 'extracting_assets', 'planning_l3'}
                        else 'planning_l3'
                    ),
                    'receivedChars': cumulative_chars,
                    'receivedTokens': cumulative_tokens,
                    'totalSegments': total_segments,
                    'coveredSegmentIndex': 0,
                    'activeSegmentId': plan.segments[0].segment_id if plan.segments else None,
                    'latestAssets': scanned_p1['latestAssets'],
                    'latestL3Segments': scanned_p1['latestL3Segments'],
                    'latestShots': [],
                    'streamingPreview': scanned_p1.get('streamingPreview'),
                }

        p1_raw = ''.join(p1_chunks)
        if not p1_raw.strip():
            raise HarnessValidationError(['Pass 1 (L2+L3) returned empty output.'])

        scanned_p1_final = pass1_scanner.scan(p1_raw)
        sig_p1_final = (
            str(scanned_p1_final['currentPhase']),
            len(scanned_p1_final['latestAssets']),
            len(scanned_p1_final['latestL3Segments']),
        )
        if sig_p1_final != last_p1_sig:
            last_p1_sig = sig_p1_final
            yield {
                'type': 'llm_delta',
                'attempt': 1,
                'currentPhase': (
                    scanned_p1_final['currentPhase']
                    if scanned_p1_final['currentPhase'] in {'thinking', 'initializing', 'extracting_assets', 'planning_l3'}
                    else 'planning_l3'
                ),
                'receivedChars': cumulative_chars,
                'receivedTokens': cumulative_tokens,
                'totalSegments': total_segments,
                'coveredSegmentIndex': 0,
                'activeSegmentId': plan.segments[0].segment_id if plan.segments else None,
                'latestAssets': scanned_p1_final['latestAssets'],
                'latestL3Segments': scanned_p1_final['latestL3Segments'],
                'latestShots': [],
                'streamingPreview': scanned_p1_final.get('streamingPreview'),
            }

        p1_closed = _salvage_pass1_l2_l3(p1_raw, plan, style, explicit_title)
        pass_telemetry.append(
            f"pass1(L2+L3):finish={p1_finish_reason},assets={len(p1_closed['assets'])},l3={len(p1_closed['l3Segments'])},dt={round(time.monotonic() - t_p1, 2)}s"
        )

        if p1_closed.get('rawScenesFromPass1'):
            try:
                sb_direct, notes_direct = validate_and_compile_llm_storyboard(
                    p1_raw,
                    plan,
                    explicit_title=explicit_title,
                    style=style,
                )
                l5_direct = run_l5_gate_checklist(sb_direct, locale=ui_loc)
                all_sh_direct = [sh for sc in sb_direct.scenes for sh in sc.shots]
                yield {
                    'type': 'l2_assets_ready',
                    'attempt': 1,
                    'assets': [{'key': a.key, 'kind': a.kind, 'name': a.name} for a in sb_direct.assets],
                }
                yield {
                    'type': 'l3_segments_ready',
                    'attempt': 1,
                    'segments': [
                        {'id': s.id, 'sceneId': s.sceneId, 'function': s.function, 'event': s.event, 'budgetSec': s.budgetSec}
                        for s in sb_direct.l3Segments
                    ],
                }
                yield {
                    'type': 'verifying',
                    'attempt': 1,
                    'verified': l5_direct.passed,
                    'receivedChars': cumulative_chars,
                    'receivedTokens': cumulative_tokens,
                    'assetsClosed': len(sb_direct.assets),
                    'shotsCount': len(all_sh_direct),
                    'locatorsMapped': sum(len(sh.sources) for sh in all_sh_direct),
                    'timingWarningsCount': len(check_storyboard_dialogue_timing(sb_direct)),
                }
                yield {'type': 'l5_gate_report', 'l5Checklist': l5_direct.model_dump(mode='json')}
                yield {
                    'type': '_harness_done',
                    'storyboard': sb_direct,
                    'l5Checklist': l5_direct,
                    'breakdownMeta': StoryboardBreakdownMeta(
                        engine='llm',
                        modelConfigId=cfg_uuid,
                        modelName=model_name,
                        harnessValidated=l5_direct.passed,
                        repairAttempts=0,
                        notes=tuple(notes_direct),
                    ),
                }
                return
            except (HarnessValidationError, ValueError):
                pass

        l2_assets: list[dict[str, Any]] = p1_closed['assets']
        l3_segments: list[dict[str, Any]] = p1_closed['l3Segments']
        live_asset_previews = [{'key': a['key'], 'kind': a['kind'], 'name': a['name'][:60]} for a in l2_assets]
        live_l3_previews = [
            {
                'id': s['id'],
                'sceneId': s['sceneId'],
                'function': s['function'],
                'event': s['event'][:100],
                'budgetSec': float(s['budgetSec']),
            }
            for s in l3_segments
        ]

        yield {'type': 'l2_assets_ready', 'attempt': 1, 'assets': live_asset_previews}
        yield {'type': 'l3_segments_ready', 'attempt': 1, 'segments': live_l3_previews}

        batches = _plan_l4_batches(plan, l3_segments)
        shots_by_scene_id: OrderedDict[str, tuple[str, list[dict[str, Any]]]] = OrderedDict()
        all_shot_previews: list[dict[str, Any]] = []
        global_covered_seg_ids: set[str] = set()
        def covered_prefix(cited: set[str]) -> int:
            return next((i for i, seg in enumerate(plan.segments)
                         if seg.kind in {'action', 'dialogue'} and seg.segment_id not in cited), total_segments)

        completed_l3_ids: set[str] = set()
        prev_shot_continuity: dict[str, Any] | None = None
        active_overlay_text: str | None = None

        for batch in batches:
            sc_id = batch.scene_id
            sc_title = batch.scene_title
            if sc_id not in shots_by_scene_id:
                shots_by_scene_id[sc_id] = (sc_title, [])
            scene_shot_list = shots_by_scene_id[sc_id][1]

            default_batch_l3_id = str(batch.l3_segments[0]['id']) if batch.l3_segments else f'{sc_id}-seg1'
            pending_source_segments = batch.source_segments
            batch_salvaged_shots: list[dict[str, Any]] = []
            continuation_note: str | None = None

            for sub_round in range(3):
                if not pending_source_segments:
                    break
                t_b = time.monotonic()
                next_shot_idx = len(scene_shot_list) + len(batch_salvaged_shots) + 1
                if sub_round == 0:
                    sub_min = batch.target_shot_min
                    sub_max = batch.target_shot_max
                else:
                    rem_cap = max(1, batch.target_shot_max - len(batch_salvaged_shots))
                    sub_min = 1
                    sub_max = max(2, min(4, rem_cap + 1))

                b_messages = build_l4_batch_messages(
                    plan=plan,
                    style=style,
                    l2_assets=l2_assets,
                    scene_id=sc_id,
                    scene_title=sc_title,
                    l3_segments=batch.l3_segments,
                    source_segments=pending_source_segments,
                    next_shot_index=next_shot_idx,
                    target_shot_min=sub_min,
                    target_shot_max=sub_max,
                    prev_shot_continuity=prev_shot_continuity,
                    active_overlay_text=active_overlay_text,
                    continuation_note=continuation_note,
                )

                b_chunks: list[str] = []
                b_finish = 'stop'
                prior_previews_len = len(all_shot_previews)
                prior_salvaged_len = len(batch_salvaged_shots)
                last_b_sig: tuple[int, int, str] = (-1, -1, '')
                last_b_emit = 0.0
                last_b_scan = 0.0
                last_b_scan_chars = 0
                b_chars = 0
                first_pending_sid = pending_source_segments[0].segment_id

                async for chunk_ev in _stream_chat_completion(
                    config,
                    b_messages,
                    llm_stream=llm_stream,
                    llm_complete=llm_complete,
                ):
                    ev_t = chunk_ev.get('type')
                    if ev_t == 'thinking':
                        continue
                    if ev_t == 'truncated':
                        b_finish = str(chunk_ev.get('finishReason') or 'length')
                        continue

                    piece = str(chunk_ev.get('text') or '')
                    if not piece:
                        continue
                    b_chunks.append(piece)
                    b_chars += len(piece)
                    cumulative_chars += len(piece)
                    cumulative_tokens += 1 if len(piece) <= 12 else max(1, round(len(piece) / 3.2))

                    now = time.monotonic()
                    if (
                        last_b_scan_chars > 0
                        and (b_chars - last_b_scan_chars) < _next_stream_scan_stride(last_b_scan_chars)
                    ):
                        continue
                    last_b_scan = now
                    last_b_scan_chars = b_chars
                    _, live_sub_previews, live_sub_segs, live_card = _scan_batch_shots_stream(
                        ''.join(b_chunks),
                        scene_title=sc_title,
                        next_shot_index=next_shot_idx,
                        scene_id=sc_id,
                        seg_index_by_id=seg_index_by_id,
                    )
                    combined_previews = [*all_shot_previews[:prior_previews_len + prior_salvaged_len], *live_sub_previews]
                    temp_covered = set(global_covered_seg_ids) | set(live_sub_segs)
                    live_cov_idx = covered_prefix(temp_covered)
                    active_sid = live_sub_segs[-1] if live_sub_segs else first_pending_sid

                    live_preview_sig = str((live_card or {}).get('visualText') or (live_card or {}).get('dialogueText') or '')[:24]
                    sig_b = (len(combined_previews), live_cov_idx, live_preview_sig)
                    if sig_b != last_b_sig or (now - last_b_emit) >= 0.07:
                        last_b_sig = sig_b
                        last_b_emit = now
                        yield {
                            'type': 'llm_delta',
                            'attempt': 1,
                            'currentPhase': 'staging_shots',
                            'receivedChars': cumulative_chars,
                            'receivedTokens': cumulative_tokens,
                            'totalSegments': total_segments,
                            'coveredSegmentIndex': live_cov_idx,
                            'activeSegmentId': active_sid,
                            'latestAssets': live_asset_previews,
                            'latestL3Segments': live_l3_previews,
                            'latestShots': combined_previews,
                            'streamingPreview': live_card,
                        }

                b_raw = ''.join(b_chunks)
                sub_raw_shots, sub_previews, sub_cov_segs, _ = _scan_batch_shots_stream(
                    b_raw,
                    scene_title=sc_title,
                    next_shot_index=next_shot_idx,
                    scene_id=sc_id,
                    seg_index_by_id=seg_index_by_id,
                )
                l3_owner_by_src_sid: dict[str, str] = {}
                for b_l3_unit in batch.l3_segments:
                    for owned_sid in (b_l3_unit.get('segmentIds') or ()):
                        l3_owner_by_src_sid[str(owned_sid)] = str(b_l3_unit['id'])
                valid_batch_l3_ids = {str(b_l3_unit['id']) for b_l3_unit in batch.l3_segments}

                cleaned_sub_shots: list[dict[str, Any]] = []
                for idx_s, sh_d in enumerate(sub_raw_shots):
                    sh_copy = _normalize_raw_shot_aliases(sh_d)
                    sh_copy.setdefault('number', f'{sc_id}-{next_shot_idx + idx_s:02d}')
                    all_sids = [
                        str(sid).strip()
                        for sid in (sh_copy.get('segmentIds') or ())
                        if str(sid).strip()
                    ]
                    valid_sids = [sid for sid in all_sids if sid in seg_index_by_id]
                    sh_copy['segmentIds'] = all_sids
                    inferred_l3 = next(
                        (l3_owner_by_src_sid[sid] for sid in valid_sids if sid in l3_owner_by_src_sid),
                        None,
                    )
                    if inferred_l3:
                        sh_copy['segmentId'] = inferred_l3
                    elif str(sh_copy.get('segmentId') or '') not in valid_batch_l3_ids:
                        sh_copy['segmentId'] = default_batch_l3_id
                    cleaned_sub_shots.append(sh_copy)

                batch_salvaged_shots.extend(cleaned_sub_shots)
                for sid in sub_cov_segs:
                    if sid in seg_index_by_id:
                        global_covered_seg_ids.add(sid)
                for sh_c in cleaned_sub_shots:
                    for sid in sh_c['segmentIds']:
                        if sid in seg_index_by_id:
                            global_covered_seg_ids.add(sid)

                rebuilt_sub_previews = [
                    _shot_dict_to_preview(
                        sh_c,
                        fallback_index=i + 1,
                        scene_title=sc_title,
                        seg_index_by_id=seg_index_by_id,
                    )[0]
                    for i, sh_c in enumerate(batch_salvaged_shots)
                ]
                all_shot_previews = [*all_shot_previews[:prior_previews_len], *rebuilt_sub_previews]
                if cleaned_sub_shots:
                    last_sh = cleaned_sub_shots[-1]
                    if last_sh.get('overlayText') and str(last_sh['overlayText']).strip() not in {'延续上镜字幕', 'null', 'None'}:
                        active_overlay_text = str(last_sh['overlayText']).strip()
                    elif not last_sh.get('overlayContinueFromPrev'):
                        active_overlay_text = None
                    prev_shot_continuity = {
                        'number': last_sh.get('number'),
                        'sceneId': sc_id,
                        'shotSizeAndAngle': last_sh.get('shotSizeAndAngle'),
                        'subjectRefs': last_sh.get('subjectRefs'),
                        'actionAndLanding': str(last_sh.get('actionAndLanding') or last_sh.get('motionPrompt') or '')[:120],
                    }

                pass_telemetry.append(
                    f'batch{batch.batch_index}.{sub_round + 1}({sc_id}):finish={b_finish},shots={len(cleaned_sub_shots)},dt={round(time.monotonic() - t_b, 2)}s'
                )

                uncovered_in_batch = _find_uncovered_segments_after_batch(
                    pending_source_segments,
                    cleaned_sub_shots,
                    was_truncated=(b_finish != 'stop' or not cleaned_sub_shots),
                )
                if not uncovered_in_batch:
                    pending_source_segments = ()
                    break

                if sub_round < 1:
                    continuation_rescues += 1
                    pending_source_segments = uncovered_in_batch
                    continuation_note = (
                        'CONTINUATION: Prior output truncated before covering these remaining segments in this batch. '
                        'Stage ONLY these remaining `batchSourceSegments`, preserving every spoken `dialogue` line word-for-word verbatim.'
                    )
                    logger.info(
                        'drama.batch_continuation scene=%s batch=%d sub_round=%d remaining_segments=%d finish=%s',
                        sc_id,
                        batch.batch_index,
                        sub_round + 1,
                        len(uncovered_in_batch),
                        b_finish,
                    )
                else:
                    pending_source_segments = ()
                    break

            scene_diag_issues = _diagnose_scene_l4_output(
                batch_salvaged_shots,
                batch.source_segments,
                l2_assets,
                valid_segment_ids=set(seg_index_by_id),
            )
            if scene_diag_issues:
                continuation_rescues += 1
                yield {
                    'type': 'repairing',
                    'attempt': 2,
                    'sceneId': sc_id,
                    'issueCount': len(scene_diag_issues),
                    'issuesPreview': _localize_harness_reason(scene_diag_issues, ui_loc),
                }
                try:
                    repaired_scene_shots = await _repair_single_scene_via_llm(
                        config=config,
                        plan=plan,
                        style=style,
                        l2_assets=l2_assets,
                        scene_id=sc_id,
                        scene_title=sc_title,
                        l3_segments=batch.l3_segments,
                        source_segments=batch.source_segments,
                        current_shots=batch_salvaged_shots,
                        diagnostic_issues=scene_diag_issues,
                        llm_stream=llm_stream,
                        llm_complete=llm_complete,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as repair_exc:
                    logger.warning('drama.scene_repair_failed scene=%s err=%s', sc_id, repair_exc)
                    repaired_scene_shots = None

                if repaired_scene_shots:
                    normalized_repaired: list[dict[str, Any]] = []
                    for idx_r, r_sh in enumerate(repaired_scene_shots):
                        r_copy = _normalize_raw_shot_aliases(r_sh)
                        r_copy.setdefault('number', f'{sc_id}-{len(scene_shot_list) + idx_r + 1:02d}')
                        r_sids = [
                            str(sid).strip()
                            for sid in (r_copy.get('segmentIds') or ())
                            if str(sid).strip()
                        ]
                        r_copy['segmentIds'] = r_sids
                        if not r_copy.get('segmentId'):
                            r_copy['segmentId'] = default_batch_l3_id
                        normalized_repaired.append(r_copy)
                    batch_salvaged_shots = normalized_repaired
                    pass_telemetry.append(f'repair({sc_id}):shots={len(batch_salvaged_shots)}')

            all_shot_previews = [
                *all_shot_previews[:prior_previews_len],
                *[
                    _shot_dict_to_preview(
                        sh_c,
                        fallback_index=i + 1,
                        scene_title=sc_title,
                        seg_index_by_id=seg_index_by_id,
                    )[0]
                    for i, sh_c in enumerate(batch_salvaged_shots)
                ],
            ]

            scene_shot_list.extend(batch_salvaged_shots)
            global_covered_seg_ids.difference_update(s.segment_id for s in batch.source_segments)
            global_covered_seg_ids.update(
                sid for sh in batch_salvaged_shots for sid in sh['segmentIds'] if sid in seg_index_by_id
            )
            for b_l3 in batch.l3_segments:
                if all(sid in global_covered_seg_ids for sid in b_l3['segmentIds']
                       if plan.segment_map[sid].kind in {'action', 'dialogue'}):
                    completed_l3_ids.add(str(b_l3['id']))
            yield {
                'type': 'l4_segment_progress',
                'attempt': 1,
                'completedSegments': min(len(l3_segments), len(completed_l3_ids)),
                'totalL3Segments': len(l3_segments),
                'currentSegmentId': default_batch_l3_id,
                'shotsReady': len(all_shot_previews),
            }
            yield {
                'type': 'llm_delta',
                'attempt': 1,
                'currentPhase': 'staging_shots',
                'receivedChars': cumulative_chars,
                'receivedTokens': cumulative_tokens,
                'totalSegments': total_segments,
                'coveredSegmentIndex': covered_prefix(global_covered_seg_ids),
                'activeSegmentId': batch.source_segments[-1].segment_id if batch.source_segments else None,
                'latestAssets': live_asset_previews,
                'latestL3Segments': live_l3_previews,
                'latestShots': all_shot_previews,
                'streamingPreview': None,
            }

        for sc_id, (_, sc_shots) in shots_by_scene_id.items():
            _number_scene_shots(sc_id, sc_shots, l2_assets)
        assembled_scenes = [
            {
                'sceneId': sc_id,
                'title': sc_title,
                'shots': sc_shots,
            }
            for sc_id, (sc_title, sc_shots) in shots_by_scene_id.items()
            if sc_shots
        ]
        covered_l3_set = {
            str(sh.get('segmentId') or '')
            for _, (_, sc_shots) in shots_by_scene_id.items()
            for sh in sc_shots
        }
        pruned_l3_segments = [s for s in l3_segments if str(s['id']) in covered_l3_set] or l3_segments
        assembled_payload = {
            'episodeId': p1_closed['episodeId'],
            'title': p1_closed['title'],
            'overview': p1_closed['overview'],
            **({'visualMotifPolarity': p1_closed['visualMotifPolarity']} if p1_closed.get('visualMotifPolarity') else {}),
            'assets': l2_assets,
            'l3Segments': pruned_l3_segments,
            'scenes': assembled_scenes,
        }

        yield {
            'type': 'verifying',
            'attempt': 1,
            'receivedChars': cumulative_chars,
            'receivedTokens': cumulative_tokens,
            'assetsDetected': len(l2_assets),
            'shotsDetected': len(all_shot_previews),
        }

        storyboard, validation_notes, unresolved_issues = _compile_llm_storyboard_with_diagnostics(
            json.dumps(assembled_payload, ensure_ascii=False),
            plan,
            explicit_title=explicit_title,
            style=style,
            allow_unresolved=True,
            ui_locale=ui_loc,
        )
        logger.info('drama.multipass_completed model=%s stats=%s', model_name, ' | '.join(pass_telemetry))

        timing_warnings = check_storyboard_dialogue_timing(storyboard)
        summary_notes = list(validation_notes)
        if continuation_rescues > 0:
            summary_notes.insert(
                0,
                f'分层流式拆镜已完成 {len(batches)} 批 L4 编排（含 {continuation_rescues} 次单场定向修补/续写）。'
                if ui_loc == 'zh-CN'
                else f'Completed {len(batches)} layered L4 batches (including {continuation_rescues} scene repair/continuation pass(es)).',
            )
        if timing_warnings:
            summary_notes.append(
                f'检测到 {len(timing_warnings)} 处台词预计朗读时长超过镜头设定时长。'
                if ui_loc == 'zh-CN'
                else f'Detected {len(timing_warnings)} shot(s) whose spoken dialogue exceeds the allotted shot duration.'
            )

        all_compiled_shots = [sh for sc in storyboard.scenes for sh in sc.shots]
        l5_gate = run_l5_gate_checklist(storyboard, locale=ui_loc)
        is_honestly_verified = bool(
            len(unresolved_issues) == 0
            and l5_gate.passed
            and l5_gate.missingDialogueCount == 0
        )
        yield {
            'type': 'verifying',
            'attempt': 1,
            'verified': is_honestly_verified,
            'receivedChars': cumulative_chars,
            'receivedTokens': cumulative_tokens,
            'assetsClosed': len(storyboard.assets),
            'shotsCount': len(all_compiled_shots),
            'locatorsMapped': sum(len(sh.sources) for sh in all_compiled_shots),
            'timingWarningsCount': len(timing_warnings),
        }
        yield {
            'type': 'l5_gate_report',
            'l5Checklist': l5_gate.model_dump(mode='json'),
        }
        yield {
            'type': '_harness_done',
            'storyboard': storyboard,
            'l5Checklist': l5_gate,
            'breakdownMeta': StoryboardBreakdownMeta(
                engine='llm',
                modelConfigId=cfg_uuid,
                modelName=model_name,
                harnessValidated=is_honestly_verified,
                repairAttempts=continuation_rescues,
                notes=tuple(summary_notes),
            ),
        }
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        raw_err_str = (
            _localize_harness_reason(exc.issues, ui_loc)
            if isinstance(exc, HarnessValidationError)
            else _localize_harness_reason(str(exc).strip() or type(exc).__name__, ui_loc)
        )
        if parse_mode == 'llm':
            _raise_or_wrap_llm_failure(
                exc,
                model_name=model_name,
                reason=raw_err_str,
                ui_loc=ui_loc,
                default_status=422 if isinstance(exc, HarnessValidationError) else 502,
            )
        fallback_plan = await asyncio.to_thread(rule_fallback_fn)
        note = (
            f'AI 导演模型（{model_name}）暂不可用，已自动回退为确定性规则拆镜：{raw_err_str[:160]}'
            if ui_loc == 'zh-CN'
            else f'AI director model ({model_name}) was unavailable; fell back to deterministic rule breakdown: {raw_err_str[:160]}'
        )
        yield {
            'type': '_harness_done',
            'storyboard': fallback_plan,
            'breakdownMeta': StoryboardBreakdownMeta(
                engine='rule_fallback',
                modelConfigId=cfg_uuid,
                modelName=model_name,
                harnessValidated=True,
                repairAttempts=continuation_rescues,
                notes=(note,),
            ),
        }


async def stream_llm_storyboard_harness(
    plan: AnchoredScriptPlan,
    *,
    config: dict,
    explicit_title: str | None,
    style: DramaStyleSpec,
    parse_mode: StoryboardParseMode,
    locale: str | None,
    rule_fallback_fn: Callable[[], Storyboard],
    llm_stream: Callable[[dict, ChatRequest], Any] | None = None,
    llm_complete: Callable[[dict, ChatRequest], Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Stream real-time `llm_delta`, `verifying`, `repairing`, and final `('_harness_done', ...)` events."""
    if _should_use_multipass_breakdown(plan, llm_stream=llm_stream, llm_complete=llm_complete):
        async for ev in _stream_multipass_storyboard_harness(
            plan,
            config=config,
            explicit_title=explicit_title,
            style=style,
            parse_mode=parse_mode,
            locale=locale,
            rule_fallback_fn=rule_fallback_fn,
            llm_stream=llm_stream,
            llm_complete=llm_complete,
        ):
            yield ev
        return

    ui_loc = normalize_drama_locale(locale) or plan.content_locale
    model_name = str(config.get('modelId') or config.get('name') or 'LLM')
    raw_cfg_id = config.get('id')
    cfg_uuid: UUID | None = None
    if raw_cfg_id:
        try:
            cfg_uuid = UUID(str(raw_cfg_id))
        except ValueError:
            cfg_uuid = None

    repair_feedback: tuple[str, str] | None = None
    repair_attempts = 0
    last_error_summary = ''
    scanner = IncrementalStoryboardStreamScanner(plan, expand_raw_assets=_expand_raw_l2_asset_items)

    for attempt in range(2):
        messages = build_director_messages(
            plan,
            explicit_title=explicit_title,
            style=style,
            repair_feedback=repair_feedback,
        )
        accumulated_chunks: list[str] = []
        received_chars = 0
        received_tokens = 0
        last_emit_time = 0.0
        last_scan_time = 0.0
        last_scan_chars = 0
        last_structural_sig: tuple[str, int, int, int, int, str] = ('', -1, -1, -1, -1, '')
        emitted_l2_ready = False
        emitted_l3_ready = False
        last_emitted_l4_seg_count = 0

        try:
            async for chunk_ev in _stream_chat_completion(
                config,
                messages,
                llm_stream=llm_stream,
                llm_complete=llm_complete,
            ):
                if chunk_ev.get('type') == 'thinking':
                    now = time.monotonic()
                    if last_structural_sig[0] != 'thinking':
                        last_structural_sig = ('thinking', 0, 0, 0, 0, '')
                        last_emit_time = now
                        yield {
                            'type': 'llm_delta',
                            'attempt': attempt + 1,
                            'currentPhase': 'thinking',
                            'receivedChars': received_chars,
                            'receivedTokens': received_tokens,
                            'totalSegments': scanner.total_segments,
                            'coveredSegmentIndex': 0,
                            'activeSegmentId': None,
                            'latestAssets': [],
                            'latestL3Segments': [],
                            'latestShots': [],
                            'streamingPreview': None,
                        }
                    continue
                if chunk_ev.get('type') == 'truncated':
                    continue

                piece = str(chunk_ev.get('text') or '')
                if not piece:
                    continue
                accumulated_chunks.append(piece)
                received_chars += len(piece)
                received_tokens += 1 if len(piece) <= 12 else max(1, round(len(piece) / 3.2))

                now = time.monotonic()
                if (
                    last_scan_chars > 0
                    and (received_chars - last_scan_chars) < _next_stream_scan_stride(last_scan_chars)
                ):
                    continue
                last_scan_time = now
                last_scan_chars = received_chars
                full_so_far = ''.join(accumulated_chunks)
                scanned = scanner.scan(full_so_far)

                if scanned['l2Closed'] and not emitted_l2_ready:
                    emitted_l2_ready = True
                    yield {
                        'type': 'l2_assets_ready',
                        'attempt': attempt + 1,
                        'assets': scanned['latestAssets'],
                    }
                if scanned['l3Closed'] and not emitted_l3_ready:
                    emitted_l3_ready = True
                    yield {
                        'type': 'l3_segments_ready',
                        'attempt': attempt + 1,
                        'segments': scanned['latestL3Segments'],
                    }
                if (
                    scanned['completedL3Count'] > last_emitted_l4_seg_count
                    and len(scanned['latestL3Segments']) > 0
                ):
                    last_emitted_l4_seg_count = scanned['completedL3Count']
                    yield {
                        'type': 'l4_segment_progress',
                        'attempt': 1 + attempt,
                        'completedSegments': last_emitted_l4_seg_count,
                        'totalL3Segments': len(scanned['latestL3Segments']),
                        'currentSegmentId': scanned['latestShots'][-1]['segmentId'] if scanned['latestShots'] else None,
                        'shotsReady': len(scanned['latestShots']),
                    }

                preview_sig = str((scanned.get('streamingPreview') or {}).get('visualText') or '')[:24]
                sig = (
                    str(scanned['currentPhase']),
                    len(scanned['latestAssets']),
                    len(scanned['latestL3Segments']),
                    len(scanned['latestShots']),
                    int(scanned['coveredSegmentIndex']),
                    preview_sig,
                )
                if sig != last_structural_sig or (now - last_emit_time) >= 0.08:
                    last_structural_sig = sig
                    last_emit_time = now
                    yield {
                        'type': 'llm_delta',
                        'attempt': attempt + 1,
                        'currentPhase': scanned['currentPhase'],
                        'receivedChars': received_chars,
                        'receivedTokens': received_tokens,
                        'totalSegments': scanner.total_segments,
                        'coveredSegmentIndex': scanned['coveredSegmentIndex'],
                        'activeSegmentId': scanned['activeSegmentId'],
                        'latestAssets': scanned['latestAssets'],
                        'latestL3Segments': scanned['latestL3Segments'],
                        'latestShots': scanned['latestShots'],
                        'streamingPreview': scanned.get('streamingPreview'),
                    }

            raw_reply = ''.join(accumulated_chunks)
            if raw_reply:
                scanned_final = scanner.scan(raw_reply)
                if scanned_final['l2Closed'] and not emitted_l2_ready:
                    emitted_l2_ready = True
                    yield {
                        'type': 'l2_assets_ready',
                        'attempt': attempt + 1,
                        'assets': scanned_final['latestAssets'],
                    }
                if scanned_final['l3Closed'] and not emitted_l3_ready:
                    emitted_l3_ready = True
                    yield {
                        'type': 'l3_segments_ready',
                        'attempt': attempt + 1,
                        'segments': scanned_final['latestL3Segments'],
                    }
                if (
                    scanned_final['completedL3Count'] > last_emitted_l4_seg_count
                    and len(scanned_final['latestL3Segments']) > 0
                ):
                    last_emitted_l4_seg_count = scanned_final['completedL3Count']
                    yield {
                        'type': 'l4_segment_progress',
                        'attempt': 1 + attempt,
                        'completedSegments': last_emitted_l4_seg_count,
                        'totalL3Segments': len(scanned_final['latestL3Segments']),
                        'currentSegmentId': scanned_final['latestShots'][-1]['segmentId'] if scanned_final['latestShots'] else None,
                        'shotsReady': len(scanned_final['latestShots']),
                    }
                final_preview_sig = str((scanned_final.get('streamingPreview') or {}).get('visualText') or '')[:24]
                final_sig = (
                    str(scanned_final['currentPhase']),
                    len(scanned_final['latestAssets']),
                    len(scanned_final['latestL3Segments']),
                    len(scanned_final['latestShots']),
                    int(scanned_final['coveredSegmentIndex']),
                    final_preview_sig,
                )
                if final_sig != last_structural_sig:
                    last_structural_sig = final_sig
                    yield {
                        'type': 'llm_delta',
                        'attempt': attempt + 1,
                        'currentPhase': scanned_final['currentPhase'],
                        'receivedChars': received_chars,
                        'receivedTokens': received_tokens,
                        'totalSegments': scanner.total_segments,
                        'coveredSegmentIndex': scanned_final['coveredSegmentIndex'],
                        'activeSegmentId': scanned_final['activeSegmentId'],
                        'latestAssets': scanned_final['latestAssets'],
                        'latestL3Segments': scanned_final['latestL3Segments'],
                        'latestShots': scanned_final['latestShots'],
                        'streamingPreview': scanned_final.get('streamingPreview'),
                    }
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            last_error_summary = _localize_harness_reason(str(exc).strip() or type(exc).__name__, ui_loc)
            if parse_mode == 'llm':
                _raise_or_wrap_llm_failure(
                    exc,
                    model_name=model_name,
                    reason=last_error_summary,
                    ui_loc=ui_loc,
                    default_status=502,
                )
            fallback_plan = await asyncio.to_thread(rule_fallback_fn)
            note = (
                f'AI 导演模型（{model_name}）暂不可用，已自动回退为确定性规则拆镜：{last_error_summary[:160]}'
                if ui_loc == 'zh-CN'
                else f'AI director model ({model_name}) was unavailable; fell back to deterministic rule breakdown: {last_error_summary[:160]}'
            )
            yield {
                'type': '_harness_done',
                'storyboard': fallback_plan,
                'breakdownMeta': StoryboardBreakdownMeta(
                    engine='rule_fallback',
                    modelConfigId=cfg_uuid,
                    modelName=model_name,
                    harnessValidated=True,
                    repairAttempts=repair_attempts,
                    notes=(note,),
                ),
            }
            return

        final_scan = scanner.scan(raw_reply)
        final_sig = (
            str(final_scan['currentPhase']),
            len(final_scan['latestAssets']),
            len(final_scan['latestL3Segments']),
            len(final_scan['latestShots']),
            int(final_scan['coveredSegmentIndex']),
            '',
        )
        if final_sig != last_structural_sig:
            yield {
                'type': 'llm_delta',
                'attempt': attempt + 1,
                'currentPhase': final_scan['currentPhase'],
                'receivedChars': received_chars,
                'receivedTokens': received_tokens,
                'totalSegments': scanner.total_segments,
                'coveredSegmentIndex': final_scan['coveredSegmentIndex'],
                'activeSegmentId': final_scan['activeSegmentId'],
                'latestAssets': final_scan['latestAssets'],
                'latestL3Segments': final_scan['latestL3Segments'],
                'latestShots': final_scan['latestShots'],
                'streamingPreview': None,
            }

        yield {
            'type': 'verifying',
            'attempt': attempt + 1,
            'receivedChars': received_chars,
            'receivedTokens': received_tokens,
            'assetsDetected': len(final_scan['latestAssets']),
            'shotsDetected': len(final_scan['latestShots']),
        }

        try:
            storyboard, validation_notes, unresolved_issues = _compile_llm_storyboard_with_diagnostics(
                raw_reply,
                plan,
                explicit_title=explicit_title,
                style=style,
                allow_unresolved=(attempt == 1),
                ui_locale=ui_loc,
            )
            is_verified = len(unresolved_issues) == 0
            timing_warnings = check_storyboard_dialogue_timing(storyboard)
            summary_notes = list(validation_notes)
            if repair_attempts > 0 and is_verified:
                summary_notes.insert(
                    0,
                    'Harness 自动完成 1 轮连戏与溯源结构修复并通过全部校验。'
                    if ui_loc == 'zh-CN'
                    else 'Harness completed 1 auto-repair pass and verified all continuity and provenance checks.',
                )
            if timing_warnings:
                summary_notes.append(
                    f'检测到 {len(timing_warnings)} 处台词预计朗读时长超过镜头设定时长。'
                    if ui_loc == 'zh-CN'
                    else f'Detected {len(timing_warnings)} shot(s) whose spoken dialogue exceeds the allotted shot duration.'
                )
            all_compiled_shots = [sh for sc in storyboard.scenes for sh in sc.shots]
            l5_gate = run_l5_gate_checklist(storyboard, locale=ui_loc)
            honest_ok = bool(is_verified and l5_gate.passed and l5_gate.missingDialogueCount == 0)
            yield {
                'type': 'verifying',
                'attempt': attempt + 1,
                'verified': honest_ok,
                'receivedChars': received_chars,
                'receivedTokens': received_tokens,
                'assetsClosed': len(storyboard.assets),
                'shotsCount': len(all_compiled_shots),
                'locatorsMapped': sum(len(sh.sources) for sh in all_compiled_shots),
                'timingWarningsCount': len(timing_warnings),
            }
            yield {
                'type': 'l5_gate_report',
                'l5Checklist': l5_gate.model_dump(mode='json'),
            }
            yield {
                'type': '_harness_done',
                'storyboard': storyboard,
                'l5Checklist': l5_gate,
                'breakdownMeta': StoryboardBreakdownMeta(
                    engine='llm',
                    modelConfigId=cfg_uuid,
                    modelName=model_name,
                    harnessValidated=honest_ok,
                    repairAttempts=repair_attempts,
                    notes=tuple(summary_notes),
                ),
            }
            return
        except (HarnessValidationError, ValueError) as val_err:
            issue_lines = (
                val_err.issues
                if isinstance(val_err, HarnessValidationError)
                else [str(val_err)]
            )
            formatted_issues = '\n'.join(f'{i}. {msg}' for i, msg in enumerate(issue_lines, 1))
            last_error_summary = _localize_harness_reason(issue_lines, ui_loc)
            if attempt == 0:
                repair_attempts = 1
                repair_feedback = (raw_reply, formatted_issues)
                yield {
                    'type': 'repairing',
                    'attempt': 2,
                    'issueCount': len(issue_lines),
                    'issuesPreview': last_error_summary[:200],
                }
                continue

    if parse_mode == 'llm':
        raise _storyboard_llm_failed_error(
            model_name,
            last_error_summary,
            ui_loc=ui_loc,
            status=422,
            default_reason_en='validation failed',
            default_reason_zh='结构核验未通过',
        )

    fallback_plan = await asyncio.to_thread(rule_fallback_fn)
    fallback_note = (
        f'AI 导演模型（{model_name}）输出经 1 轮自修复后仍未通过校验，已自动回退为规则拆镜：{last_error_summary[:160]}'
        if ui_loc == 'zh-CN'
        else f'AI director model ({model_name}) failed verification after 1 auto-repair pass; fell back to rule breakdown: {last_error_summary[:160]}'
    )
    yield {
        'type': '_harness_done',
        'storyboard': fallback_plan,
        'breakdownMeta': StoryboardBreakdownMeta(
            engine='rule_fallback',
            modelConfigId=cfg_uuid,
            modelName=model_name,
            harnessValidated=True,
            repairAttempts=repair_attempts,
            notes=(fallback_note,),
        ),
    }


def rebreak_l3_segment(
    storyboard: Storyboard,
    segment_id: str,
    *,
    config: dict | None = None,
    parse_mode: StoryboardParseMode = 'auto',
    director_note: str | None = None,
    locale: str | None = None,
    llm_complete: Callable[[dict, ChatRequest], Any] | None = None,
) -> tuple[Storyboard, StoryboardBreakdownMeta]:
    """Re-break ONLY the L4 shots belonging to `segment_id` while keeping all other segments 100% untouched (Step 4.1)."""
    targets = [seg for seg in storyboard.l3Segments if seg.id == segment_id]
    if len(targets) != 1:
        raise storyboard_error('storyboard_segment_missing', locale)
    target_seg = targets[0]

    content_loc = infer_drama_locale(storyboard.title, target_seg.event, fallback=locale)
    ui_loc = normalize_drama_locale(locale) or content_loc
    copy = DRAMA_CREATION_COPY[content_loc]
    style = storyboard.style or DramaStyleSpec(stylePreset='none')
    _, max_clip_ms = storyboard_clip_bounds_ms(storyboard)
    suggested_duration_ms = min(3500, max_clip_ms)
    l1 = storyboard.l1Constitution or build_l1_constitution(
        aspect_ratio=style.aspectRatio,
        style_preset=style.stylePreset,
        style_prompt=style.stylePrompt,
        min_clip_sec=min(style.minClipDurationMs, style.maxClipDurationMs) // 1000,
        max_clip_sec=style.maxClipDurationMs // 1000,
        max_reference_images=style.maxReferenceImages,
        locale=content_loc,
    )
    assets_by_key = {a.key: a for a in storyboard.assets}
    default_scene_key = next(
        (a.key for a in storyboard.assets if a.kind == 'scene' and (a.name in target_seg.sceneTitle or target_seg.sceneTitle in a.name)),
        next((a.key for a in storyboard.assets if a.kind == 'scene'), None),
    )

    scene_indices = [
        i for i, scene in enumerate(storyboard.scenes)
        if any(shot.segmentId == segment_id for shot in scene.shots)
    ] or [
        i for i, scene in enumerate(storyboard.scenes)
        if (scene.sceneId or f'{storyboard.episodeId}-{i + 1}') == target_seg.sceneId
    ]
    if len(scene_indices) != 1:
        raise storyboard_error('storyboard_segment_missing', locale)
    target_sc_idx = scene_indices[0]
    target_scene = storyboard.scenes[target_sc_idx]
    positions = [i for i, shot in enumerate(target_scene.shots) if shot.segmentId == segment_id]
    if not positions:
        labels = set(target_seg.shotIds)
        positions = [i for i, shot in enumerate(target_scene.shots) if not shot.segmentId and shot.number in labels]
    if target_scene.sceneId not in (None, target_seg.sceneId) or (target_seg.shotIds and not positions):
        raise storyboard_error('storyboard_segment_missing', locale)

    old_seg_shots = [target_scene.shots[i] for i in positions]
    fallback_citations: tuple[Citation, ...] = (
        tuple(dict.fromkeys(cit for shot in old_seg_shots for cit in shot.sources))
        if old_seg_shots
        else target_scene.shots[0].sources
    )

    prev_boundary_shot: Shot | None = None
    next_boundary_shot: Shot | None = None
    if positions:
        flat_shots = [sh for sc in storyboard.scenes for sh in sc.shots]
        offset = sum(len(sc.shots) for sc in storyboard.scenes[:target_sc_idx])
        first, last = offset + positions[0], offset + positions[-1]
        prev_boundary_shot = flat_shots[first - 1] if first else None
        next_boundary_shot = flat_shots[last + 1] if last + 1 < len(flat_shots) else None

    raw_new_shots: list[dict[str, Any]] | None = None
    engine_used: Literal['llm', 'rule_fallback', 'rule'] = 'rule'
    model_name: str | None = None
    cfg_uuid: UUID | None = None
    notes_out: list[str] = []

    if config is not None and parse_mode in {'auto', 'llm'}:
        model_name = str(config.get('modelId') or config.get('name') or 'LLM')
        if config.get('id'):
            try:
                cfg_uuid = UUID(str(config['id']))
            except ValueError:
                cfg_uuid = None
        lang_label = 'Simplified Chinese (简体中文)' if content_loc == 'zh-CN' else 'English'
        sys_msg = (
            'You are a Short-Drama Film Director re-breaking ONLY ONE isolated L3 narrative segment into 10-column L4 shots.\n'
            f'Write human-readable fields in {lang_label}.\n'
            f'{continuity_rules(content_loc)}\n'
            f'[L1 CONSTITUTION]\n{l1.compiledText}\n\n'
            'STRICT RULES:\n'
            '- Reference ONLY registered L2 asset keys (`@char_xx`, `@scene_xx`, `@prop_xx`). NEVER invent unregistered asset keys and NEVER copy L2 appearance prose into `firstFrame` or `actionAndLanding`.\n'
            '- `firstFrame`: pure t=0 frozen static frame composition (zero motion verbs).\n'
            '- `actionAndLanding`: single core action verb + clear cut landing pose.\n'
            '- Retain the original shot number for each retained event. Omit number for insertions. Update shotProse, blockingPosition, facingDirection and beatGroupId for the new cut, with clipSceneBlocking and clipAudioDirection only on each group opening.\n'
            f'- Each clip must stay within {max_clip_ms} ms. Preserve spoken lines verbatim in dialogueSpec. '
            'If one line cannot fit, split at clause boundaries with the same speaker and isContinuation=true after the first beat.\n'
            '- Vary `shotSizeAndAngle` across adjacent shots (avoid >=3 identical shot sizes in a row).\n'
            'Return ONLY valid JSON: `{"shots": [ { "durationMs": '
            f'{suggested_duration_ms}'
            ', "shotSizeAndAngle": "...", "cameraMove": "...", "subjectRefs": [{"assetKey": "@char_01"}], "counterpartRefs": [], "environmentRef": {"assetKey": "@scene_01"}, "propStateRefs": [], "lighting": "...", "firstFrame": "...", "actionAndLanding": "...", "dialogueSpec": null, "soundAndEdit": "...", "continuityFromPrev": "...", "overlayText": null, "overlayContinueFromPrev": false } ]}`.'
        )
        usr_payload = {
            'targetSegment': target_seg.model_dump(mode='json'),
            'directorInstruction': (director_note or '').strip() or None,
            'registeredL2Assets': [
                {
                    'key': a.key,
                    'kind': a.kind,
                    'name': a.name,
                    'anchor': a.anchor or a.description,
                    'isEnsemble': a.isEnsemble,
                    'baseStateLabel': a.baseStateLabel,
                    'stateEffectiveShots': a.stateEffectiveShots,
                    'stateKeys': list(
                        (a.stateOutfits if a.kind == 'character' else a.stateVariants if a.kind == 'prop' else a.timeStates).keys()
                    ),
                }
                for a in storyboard.assets
            ],
            'previousShotsInThisSegment': [
                s.model_dump(mode='json', exclude={'sources', 'pinnedAssetRevisions', 'shotKey', 'text'})
                for s in old_seg_shots
            ],
            'precedingBoundaryShot': (
                {'number': prev_boundary_shot.number, 'actionAndLanding': prev_boundary_shot.actionAndLanding or prev_boundary_shot.motionPrompt}
                if prev_boundary_shot
                else None
            ),
            'followingBoundaryShot': (
                {'number': next_boundary_shot.number, 'firstFrame': next_boundary_shot.firstFrame or next_boundary_shot.visualPrompt}
                if next_boundary_shot
                else None
            ),
        }
        messages: tuple[dict[str, str], ...] = (
            {'role': 'system', 'content': sys_msg},
            {'role': 'user', 'content': json.dumps(usr_payload, ensure_ascii=False, indent=2)},
        )
    else:
        messages = ()

    def _resolve_rebreak_asset_key(raw_tok: str, expected_kind: str | None = None) -> str | None:
        cand = strip_at_prefix(raw_tok, assets_by_key)
        if not cand:
            return None
        if cand in assets_by_key and (expected_kind is None or assets_by_key[cand].kind == expected_kind):
            return cand
        short = re.fullmatch(r'(char|scene|prop)_(\d{2}|[1-9]\d{2,5})', cand)
        pref_matches = [
            k for k, a in assets_by_key.items()
            if (expected_kind is None or a.kind == expected_kind)
            and (a.name == cand or (short and k == _slug_key(short[1], int(short[2]), a.name)))
        ]
        return pref_matches[0] if len(pref_matches) == 1 else None

    def _canonicalize_inline_refs(prose: str) -> str:
        if not prose or '@' not in prose:
            return prose

        def _repl(m: re.Match[str]) -> str:
            tok = strip_at_prefix(m[0], assets_by_key)
            resolved = _resolve_rebreak_asset_key(tok)
            return m[0].replace(tok, resolved, 1) if resolved and tok != resolved else m[0]

        return build_cjk_safe_at_token_pattern(assets_by_key).sub(_repl, prose)

    def _ref_list(raw: Any) -> list[Any]:
        return raw if isinstance(raw, list) else []

    def _parse_strict_rebreak_ref(
        raw_val: Any,
        *,
        field_name: str,
        allow_object: bool,
        expected_kind: str | None = None,
        allow_empty_scalar: bool = False,
    ) -> tuple[str | None, str | None, str | None]:
        if allow_empty_scalar and (
            raw_val is None
            or (isinstance(raw_val, str) and (not raw_val.strip() or raw_val.strip().lower() in {'null', 'none'}))
        ):
            return None, None, None
        explicit_state: str | None = None
        if isinstance(raw_val, dict):
            if not allow_object:
                return None, None, f"`{field_name}` expects string asset key tokens, got an object."
            extra_keys = set(raw_val.keys()) - {'assetKey', 'stateKey', 'revision'}
            if extra_keys:
                return (
                    None,
                    None,
                    f"`{field_name}` object uses unsupported field(s) {sorted(extra_keys)}; supply `assetKey`.",
                )
            raw_tok = raw_val.get('assetKey')
            if not isinstance(raw_tok, str) or not raw_tok.strip() or raw_tok.strip().lower() in {'null', 'none'}:
                return None, None, f"`{field_name}` object is missing a non-empty string `assetKey`."
            raw_state = raw_val.get('stateKey')
            if raw_state is not None and not isinstance(raw_state, str):
                return None, None, f"`{field_name}` `stateKey` must be a string."
            explicit_state = raw_state.strip() if isinstance(raw_state, str) and raw_state.strip() else None
        elif isinstance(raw_val, str):
            trimmed = raw_val.strip()
            if not trimmed or trimmed.lower() in {'null', 'none'}:
                return None, None, f"`{field_name}` contains an empty asset reference."
            raw_tok = trimmed
        else:
            return None, None, f"`{field_name}` entry has invalid type `{type(raw_val).__name__}`."

        base_key, parsed_state, _ = parse_entity_token(raw_tok, assets_by_key)
        clean_base = base_key.strip()
        resolved = _resolve_rebreak_asset_key(clean_base, expected_kind)
        if not resolved:
            kind_label = expected_kind or 'asset'
            return None, None, f"references undefined {kind_label} key '{clean_base or raw_tok}'."
        return resolved, (explicit_state or parsed_state), None

    def _strict_state_ref(
        raw_val: Any,
        *,
        field_name: str,
        allow_object: bool,
        expected_kind: str,
        allow_empty_scalar: bool = False,
    ) -> ShotAssetStateRef | None:
        resolved, state, err = _parse_strict_rebreak_ref(
            raw_val,
            field_name=field_name,
            allow_object=allow_object,
            expected_kind=expected_kind,
            allow_empty_scalar=allow_empty_scalar,
        )
        if err or not resolved:
            return None
        return ShotAssetStateRef(assetKey=f'@{resolved}', stateKey=state)

    def _diagnose_rebreak_candidates(candidates: list[dict[str, Any]]) -> list[str]:
        issues: list[str] = []
        prior_by_num = {shot.number: shot for shot in old_seg_shots}
        for idx_c, raw_cand in enumerate(candidates, 1):
            rsh_c = _normalize_raw_shot_aliases(raw_cand)
            label = str(rsh_c.get('number') or f'#{idx_c}').strip() or f'#{idx_c}'
            prior_c = prior_by_num.get(str(rsh_c.get('number') or '').strip())
            prose = str(rsh_c.get('shotProse') or '').strip()
            ff_raw = str(rsh_c.get('firstFrame') or '').strip()
            ff_static = static_opening_frame(ff_raw, prose)
            act_raw = str(rsh_c.get('actionAndLanding') or prose).strip()
            has_split_temporal_motion = bool(ff_raw and ff_static and ff_raw != ff_static)
            prior_had_no_motion = bool(
                prior_c is not None and not (prior_c.actionAndLanding or prior_c.motionPrompt or prior_c.shotProse)
            )
            if not ff_static or (prose and not ff_raw and ff_static == act_raw):
                issues.append(
                    f"Shot '{label}' is missing a non-empty `firstFrame` or `visualPrompt` (static composition only)."
                )
            if not act_raw and not has_split_temporal_motion and not prior_had_no_motion:
                issues.append(f"Shot '{label}' is missing a non-empty `actionAndLanding`.")

            for field_name, allow_obj, exp_kind in (
                ('subjectRefs', True, 'character'),
                ('characterKeys', False, 'character'),
                ('counterpartRefs', True, 'character'),
                ('propStateRefs', True, 'prop'),
                ('propKeys', False, 'prop'),
            ):
                raw_val = rsh_c.get(field_name)
                if raw_val is None:
                    continue
                if not isinstance(raw_val, list):
                    issues.append(f"Shot '{label}' `{field_name}` must be an array.")
                    continue
                for item in raw_val:
                    _, _, ref_err = _parse_strict_rebreak_ref(
                        item,
                        field_name=field_name,
                        allow_object=allow_obj,
                        expected_kind=exp_kind,
                    )
                    if ref_err:
                        issues.append(f"Shot '{label}' {ref_err}")

            for env_field, allow_obj in (('environmentRef', True), ('sceneKey', False)):
                env_val = rsh_c.get(env_field)
                if env_val is not None:
                    _, _, env_err = _parse_strict_rebreak_ref(
                        env_val,
                        field_name=env_field,
                        allow_object=allow_obj,
                        expected_kind='scene',
                        allow_empty_scalar=True,
                    )
                    if env_err:
                        issues.append(f"Shot '{label}' {env_err}")

            _, _, dom_err = _parse_strict_rebreak_ref(
                rsh_c.get('dominantSubjectKey'),
                field_name='dominantSubjectKey',
                allow_object=False,
                expected_kind=None,
                allow_empty_scalar=True,
            )
            if dom_err:
                issues.append(f"Shot '{label}' {dom_err}")

            _, _, sp_err = _parse_strict_rebreak_ref(
                rsh_c.get('speakerKey'),
                field_name='speakerKey',
                allow_object=False,
                expected_kind='character',
                allow_empty_scalar=True,
            )
            if sp_err:
                issues.append(f"Shot '{label}' {sp_err}")

            raw_ds_c = rsh_c.get('dialogueSpec')
            if raw_ds_c is not None and not isinstance(raw_ds_c, (dict, str)):
                issues.append(f"Shot '{label}' `dialogueSpec` must be an object, string, or null.")
            elif isinstance(raw_ds_c, dict) and raw_ds_c.get('speakerRef') is not None:
                _, _, ds_sp_err = _parse_strict_rebreak_ref(
                    raw_ds_c.get('speakerRef'),
                    field_name='dialogueSpec.speakerRef',
                    allow_object=False,
                    expected_kind='character',
                    allow_empty_scalar=True,
                )
                if ds_sp_err:
                    issues.append(f"Shot '{label}' {ds_sp_err}")

            raw_ft_c = rsh_c.get('foreshadowingTag')
            if raw_ft_c is not None and not isinstance(raw_ft_c, dict):
                issues.append(f"Shot '{label}' `foreshadowingTag` must be an object or null.")
            elif isinstance(raw_ft_c, dict) and raw_ft_c.get('assetKey') is not None:
                _, _, ft_err = _parse_strict_rebreak_ref(
                    raw_ft_c.get('assetKey'),
                    field_name='foreshadowingTag.assetKey',
                    allow_object=False,
                    expected_kind='prop',
                    allow_empty_scalar=True,
                )
                if ft_err:
                    issues.append(f"Shot '{label}' {ft_err}")

            try:
                moves = _prop_moves(rsh_c)
            except HarnessValidationError as exc:
                issues.extend(exc.issues)
                moves = []
            for move in moves:
                move_ak, _, move_err = _parse_strict_rebreak_ref(
                    move.assetKey,
                    field_name='propTransitions.assetKey',
                    allow_object=False,
                    expected_kind='prop',
                )
                if move_err or not move_ak:
                    issues.append(f"Shot '{label}' {move_err or 'references undefined prop key.'}")
                holder_ak, _, holder_err = _parse_strict_rebreak_ref(
                    move.holderRef,
                    field_name='propTransitions.holderRef',
                    allow_object=False,
                    expected_kind='character',
                    allow_empty_scalar=True,
                )
                if holder_err or (move.location == 'held') != bool(holder_ak):
                    issues.append(f"Shot '{label}' needs a registered character as holderRef only for held props.")
        return issues

    rebreak_repair_attempts = 0
    if config is not None and parse_mode in {'auto', 'llm'}:
        active_messages = messages
        try:
            for attempt_idx in range(2):
                reply_raw = asyncio.run(_invoke_chat_completion(config, active_messages, llm_complete=llm_complete))
                parsed_obj = _extract_json_object(reply_raw)
                cand_shots = parsed_obj.get('shots')
                if not cand_shots and isinstance(parsed_obj.get('clips'), list):
                    cand_shots = _flatten_clip_objects_to_shots(
                        parsed_obj['clips'], scene_id=target_seg.sceneId, next_shot_index=1,
                    )
                if not isinstance(cand_shots, list) or not cand_shots:
                    diag_errors = ['`shots` must be a non-empty array.']
                    candidates = []
                else:
                    non_dict_indices = [idx for idx, s in enumerate(cand_shots, 1) if not isinstance(s, dict)]
                    candidates = [s for s in cand_shots if isinstance(s, dict)]
                    if non_dict_indices:
                        diag_errors = [
                            f'`shots` entry #{idx} must be a JSON object.' for idx in non_dict_indices
                        ]
                        if candidates:
                            diag_errors.extend(_diagnose_rebreak_candidates(candidates))
                    elif not candidates:
                        diag_errors = ['`shots` contained no valid shot objects.']
                    else:
                        diag_errors = _diagnose_rebreak_candidates(candidates)
                if not diag_errors:
                    raw_new_shots = candidates
                    engine_used = 'llm'
                    break
                if attempt_idx == 0:
                    rebreak_repair_attempts = 1
                    formatted_diag = '\n'.join(f'{i}. {msg}' for i, msg in enumerate(diag_errors, 1))
                    active_messages = (
                        *messages,
                        {'role': 'assistant', 'content': reply_raw[:12000]},
                        {
                            'role': 'user',
                            'content': (
                                'Fix EVERY listed validation defect using ONLY registered L2 asset keys '
                                'and non-empty static `firstFrame` + `actionAndLanding`. Return ONLY valid JSON `{"shots": [...]}`:\n'
                                f'{formatted_diag}'
                            ),
                        },
                    )
                    continue
                raise HarnessValidationError(diag_errors)
        except Exception as exc:
            reason_msg = (
                _localize_harness_reason(exc.issues, ui_loc)
                if isinstance(exc, HarnessValidationError)
                else _localize_harness_reason(str(exc), ui_loc)
            )
            if parse_mode == 'llm':
                status_code = 422 if isinstance(exc, HarnessValidationError) else 502
                _raise_or_wrap_llm_failure(
                    exc,
                    model_name=model_name or 'LLM',
                    reason=reason_msg,
                    ui_loc=ui_loc,
                    default_status=status_code,
                )
            engine_used = 'rule_fallback'
            notes_out.append(reason_msg[:180])

    sc_id_str = target_seg.sceneId
    rebuilt_seg_shots: list[Shot] = []
    if raw_new_shots is None:
        scales = (
            ('Medium Shot · Eye Level', 'Close-Up · Slight Low Angle', 'Wide Shot · High Angle')
            if content_loc == 'en-US' else ('中景·平视', '近景·微仰', '全景·俯视')
        )
        for idx, shot in enumerate(old_seg_shots):
            framing = scales[idx % len(scales)]
            size, _, angle = framing.partition('·')
            opening = static_opening_frame(shot.firstFrame or shot.visualPrompt, shot.shotProse) or target_scene.title
            rebuilt_seg_shots.append(shot.model_copy(update={
                'shotSizeAndAngle': framing, 'shotSize': size.strip(), 'cameraAngle': angle.strip(),
                'firstFrame': opening, 'visualPrompt': opening, 'segmentId': segment_id,
            }))
        raw_new_shots = [] if rebuilt_seg_shots else [{
            'firstFrame': target_scene.title, 'actionAndLanding': target_seg.event, 'shotSizeAndAngle': scales[0],
        }]

    used_ids = {shot.number for shot in target_scene.shots}
    old_by_number = {shot.number: shot for shot in old_seg_shots}
    retained = {str(raw.get('number') or '') for raw in raw_new_shots} & old_by_number.keys()
    last_assigned_id = target_scene.shots[positions[0] - 1].number if positions and positions[0] else None
    for idx_new, rsh in enumerate(raw_new_shots):
        prior = old_by_number.pop(str(rsh.get('number') or ''), None)
        if not retained and idx_new < len(old_seg_shots):
            prior = old_seg_shots[idx_new]
        assigned_num = prior.number if prior else next_patch_shot_id(tuple(used_ids), last_assigned_id, sc_id_str)
        cits = prior.sources if prior and len(raw_new_shots) >= len(old_seg_shots) else fallback_citations
        last_assigned_id = assigned_num
        used_ids.add(assigned_num)
        rsh = _normalize_raw_shot_aliases(rsh)

        dur_ms = parse_stream_duration_ms(rsh.get('durationMs')) or suggested_duration_ms
        direct_fields = _direct_shot_fields(rsh, _resolve_rebreak_asset_key)
        for field in ('shotProse', 'blockingPosition', 'facingDirection', 'clipSceneBlocking', 'clipAudioDirection'):
            if direct_fields[field]:
                direct_fields[field] = _canonicalize_inline_refs(direct_fields[field])
        raw_ff_str = str(rsh.get('firstFrame') or '').strip()
        ff = static_opening_frame(raw_ff_str, direct_fields['shotProse'])
        ff = _canonicalize_inline_refs(ff or target_scene.title)
        act = _canonicalize_inline_refs(
            str(rsh.get('actionAndLanding') or direct_fields['shotProse'] or raw_ff_str or ff).strip()
        )
        framing, sz_p, ang_p = _shot_framing(rsh.get('shotSizeAndAngle'))
        cmove = str(rsh.get('cameraMove') or ('Fixed' if content_loc == 'en-US' else '固定')).strip()

        s_ref_list: list[ShotAssetStateRef] = []
        seen_s_refs: set[tuple[str, str | None]] = set()
        for raw, fld, allow_obj in (
            *((item, 'subjectRefs', True) for item in _ref_list(rsh.get('subjectRefs'))),
            *((item, 'characterKeys', False) for item in _ref_list(rsh.get('characterKeys'))),
        ):
            ref = _strict_state_ref(raw, field_name=fld, allow_object=allow_obj, expected_kind='character')
            if ref is not None and (ref.assetKey, ref.stateKey) not in seen_s_refs:
                seen_s_refs.add((ref.assetKey, ref.stateKey))
                s_ref_list.append(ref)
        s_refs = tuple(s_ref_list)
        c_refs = tuple(
            dict.fromkeys(
                f'@{key}'
                for raw in _ref_list(rsh.get('counterpartRefs'))
                if (
                    key := _parse_strict_rebreak_ref(
                        raw,
                        field_name='counterpartRefs',
                        allow_object=True,
                        expected_kind='character',
                    )[0]
                )
            )
        )
        cast = [ref.assetKey for ref in s_refs] + list(c_refs)
        c_keys = list(dict.fromkeys(strip_at_prefix(key, assets_by_key) for key in cast))
        env_ref = _strict_state_ref(
            rsh.get('environmentRef'),
            field_name='environmentRef',
            allow_object=True,
            expected_kind='scene',
            allow_empty_scalar=True,
        ) or _strict_state_ref(
            rsh.get('sceneKey'),
            field_name='sceneKey',
            allow_object=False,
            expected_kind='scene',
            allow_empty_scalar=True,
        )
        if not env_ref and prior and prior.sceneKey in assets_by_key:
            env_ref = prior.environmentRef or ShotAssetStateRef(assetKey=f'@{prior.sceneKey}')
        if not env_ref and default_scene_key:
            env_ref = ShotAssetStateRef(assetKey=f'@{default_scene_key}')
        eff_sc_key = strip_at_prefix(env_ref.assetKey, assets_by_key) if env_ref else None
        p_ref_list: list[ShotAssetStateRef] = []
        seen_p_refs: set[tuple[str, str | None]] = set()
        for raw, fld, allow_obj in (
            *((item, 'propStateRefs', True) for item in _ref_list(rsh.get('propStateRefs'))),
            *((item, 'propKeys', False) for item in _ref_list(rsh.get('propKeys'))),
        ):
            ref = _strict_state_ref(raw, field_name=fld, allow_object=allow_obj, expected_kind='prop')
            if ref is not None and (ref.assetKey, ref.stateKey) not in seen_p_refs:
                seen_p_refs.add((ref.assetKey, ref.stateKey))
                p_ref_list.append(ref)
        p_refs = tuple(p_ref_list)
        p_keys = tuple(dict.fromkeys(strip_at_prefix(ref.assetKey, assets_by_key) for ref in p_refs))

        dspec_obj: ShotDialogueSpec | None = None
        dlg_line: str | None = None
        sp_key: str | None = _parse_strict_rebreak_ref(
            rsh.get('speakerKey'),
            field_name='speakerKey',
            allow_object=False,
            expected_kind='character',
            allow_empty_scalar=True,
        )[0]
        if sp_key and sp_key not in c_keys:
            c_keys.append(sp_key)
        raw_ds = rsh.get('dialogueSpec') or rsh.get('dialogue')
        if isinstance(raw_ds, str):
            raw_ds = {'speakerRef': rsh.get('speakerKey'), 'line': raw_ds}
        if isinstance(raw_ds, dict) and str(raw_ds.get('line') or '').strip():
            dlg_line = str(raw_ds['line'])
            cand_sp = (
                _parse_strict_rebreak_ref(
                    raw_ds.get('speakerRef'),
                    field_name='dialogueSpec.speakerRef',
                    allow_object=False,
                    expected_kind='character',
                    allow_empty_scalar=True,
                )[0]
                or sp_key
            )
            if cand_sp:
                sp_key = cand_sp
                if sp_key not in c_keys:
                    c_keys.append(sp_key)
            dm = str(raw_ds.get('deliveryMode') or 'on_screen')
            dspec_obj = ShotDialogueSpec(
                speakerRef=f'@{sp_key}' if sp_key else None,
                speakerLabel=assets_by_key[sp_key].name if sp_key else None,
                emotionTone=str(raw_ds.get('emotionTone') or '').strip() or None,
                deliveryMode=dm if dm in {'on_screen', 'off_screen', 'voiceover'} else 'on_screen',  # type: ignore[arg-type]
                isContinuation=bool(raw_ds.get('isContinuation', False)),
                line=dlg_line,
            )

        raw_ft_rebreak = rsh.get('foreshadowingTag')
        ftag_rebreak: ForeshadowingTag | None = None
        if isinstance(raw_ft_rebreak, dict):
            ft_role = str(raw_ft_rebreak.get('role') or '').strip().lower()
            ft_pair = str(raw_ft_rebreak.get('pairId') or '').strip()[:80]
            ft_resolved_pk = _parse_strict_rebreak_ref(
                raw_ft_rebreak.get('assetKey'),
                field_name='foreshadowingTag.assetKey',
                allow_object=False,
                expected_kind='prop',
                allow_empty_scalar=True,
            )[0]
            if ft_resolved_pk and ft_resolved_pk not in p_keys:
                p_keys = (*p_keys, ft_resolved_pk)
            if ft_role in {'plant', 'payoff'} and ft_pair:
                ftag_rebreak = ForeshadowingTag(
                    role=ft_role,  # type: ignore[arg-type]
                    pairId=ft_pair,
                    assetKey=f'@{ft_resolved_pk}' if ft_resolved_pk else None,
                )

        snd = str(rsh.get('soundAndEdit') or rsh.get('soundCue') or '').strip() or None
        pinned = {
            ak: assets_by_key[ak].revision
            for ak in (eff_sc_key, *c_keys, *p_keys)
            if ak and ak in assets_by_key
        }
        txt_lines = [copy['visual_prefix'].format(value=ff)]
        if dlg_line:
            sp_nm = assets_by_key[sp_key].name if sp_key else ''
            txt_lines.append(f"{sp_nm}{copy['speaker_sep']}{dlg_line}" if sp_nm else copy['dialogue_prefix'].format(value=dlg_line))
        if snd:
            txt_lines.append(copy['sound_prefix'].format(value=snd))

        rebuilt_seg_shots.append(
            Shot(
                number=assigned_num,
                shotKey=(prior.shotKey if prior else None) or re.sub(r'[^A-Za-z0-9_\-]+', '_', f'seg_{segment_id}_{assigned_num}')[:96],
                durationMs=dur_ms,
                text='\n'.join(txt_lines),
                sources=cits,
                characterKeys=tuple(c_keys),
                sceneKey=eff_sc_key,
                propKeys=p_keys,
                visualPrompt=ff,
                motionPrompt=act,
                speakerKey=sp_key,
                dialogue=dlg_line,
                soundCue=snd,
                sceneId=sc_id_str,
                segmentId=segment_id,
                shotSizeAndAngle=framing,
                shotSize=sz_p,
                cameraAngle=ang_p,
                cameraMove=cmove,
                subjectRefs=s_refs,
                counterpartRefs=c_refs,
                environmentRef=env_ref,
                propStateRefs=p_refs,
                lighting=str(rsh.get('lighting') or '').strip() or None,
                firstFrame=ff,
                actionAndLanding=act,
                dialogueSpec=dspec_obj,
                soundAndEdit=snd,
                continuityFromPrev=str(rsh.get('continuityFromPrev') or '').strip() or None,
                overlayText=str(rsh.get('overlayText') or '').strip() or None if rsh.get('overlayText') else None,
                overlayContinueFromPrev=bool(rsh.get('overlayContinueFromPrev', False)),
                foreshadowingTag=ftag_rebreak,
                pinnedAssetRevisions=pinned,
                **direct_fields,
            )
        )

    replaced = set(positions)
    new_scene_shots = [shot for i, shot in enumerate(target_scene.shots) if i not in replaced]
    insert_at = positions[0] if positions else len(new_scene_shots)
    new_scene_shots[insert_at:insert_at] = rebuilt_seg_shots

    new_scenes = tuple(
        sc.model_copy(update={'shots': tuple(new_scene_shots)}) if idx_s == target_sc_idx else sc
        for idx_s, sc in enumerate(storyboard.scenes)
    )
    new_l3 = tuple(
        seg.model_copy(update={'shotIds': tuple(s.number for s in rebuilt_seg_shots)})
        if seg.id == segment_id
        else seg
        for seg in storyboard.l3Segments
    )
    updated_sb, _ = auto_optimize_storyboard_timing(
        storyboard.model_copy(update={'scenes': new_scenes, 'l3Segments': new_l3}),
        enforce_limits_only=True, segment_id=segment_id, max_dialogue_subshot_ms=6500,
    )
    l5_rebreak = run_l5_gate_checklist(updated_sb, locale=ui_loc)
    honest_rebreak_valid = bool(
        engine_used != 'rule_fallback'
        and l5_rebreak.passed
        and l5_rebreak.missingDialogueCount == 0
        and not any(
            it.code in {'l4_missing_first_frame', 'l4_missing_action_landing'}
            for it in l5_rebreak.items
        )
    )
    meta = StoryboardBreakdownMeta(
        engine=engine_used,
        modelConfigId=cfg_uuid,
        modelName=model_name,
        harnessValidated=honest_rebreak_valid,
        repairAttempts=rebreak_repair_attempts,
        notes=tuple(notes_out),
    )
    return updated_sb, meta
