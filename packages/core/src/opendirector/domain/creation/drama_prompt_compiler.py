"""Stage 4 · Single Clean-Room 3-Part Generative Prompt Compiler.

Compiles structured Stage 1..3 domain objects (`Storyboard` + `ClipPlan` / `Shot`)
into localized (`zh-CN` / `en-US`) 3-part clean-room prompts:
1. `【场景与落位】` / `[Scene & Blocking]`
2. `【镜头序列】` / `[Shot Sequence]`
3. `【声音要求】` / `[Audio Direction]`

Eliminates by construction:
- 800-char appearance dossier dumps & `禁区：` negative prompt walls
- CJK-adjacent `@ID` token leaks
- Post-expansion duplicated entity names / aliases / prop suffixes
- Redundant `'Speaker:'` prefixes inside quoted utterances
- Unrelated props/characters from sibling shots
- Contradictory single-speaker lip-sync footers
"""
from __future__ import annotations

from collections import Counter
from difflib import SequenceMatcher
from collections.abc import Sequence, Set as AbstractSet
import re
from typing import Any

from pydantic import Field

from .base import Contract
from .drama_clip_planner import ClipPlan, scoped_clip_shots
from .drama_continuity import PropOpenings, prop_continuity, static_placement
from .drama_registry import (
    CLEAN_ROOM_PROMPT_META_WORDS,
    STYLE_PHOTOGRAPHIC_TERMS,
    STYLE_PHOTOGRAPHIC_TERMS_EN,
    clean_and_expand_prose,
    clean_visual_entity_name,
    compute_compile_clip_duration_ms,
    concise_entity_disambiguation,
    dedupe_expanded_entity_mentions,
    parse_entity_token,
    resolve_entity_state_tag,
    resolve_live_l2_revisions,
    resolve_state_effective_shot_map,
    sanitize_clean_room_prompt,
    sanitize_visual_state_snapshot,
    shot_order_tuple,
    strip_at_prefix,
    strip_burned_in_text_prose,
    strip_non_diegetic_audio_and_subtitle_clauses,
    visible_asset_mentions,
    visible_shot_assets,
)
from .drama_script import (
    static_opening_frame,
    DialogueTurn,
    Shot,
    collect_shot_referenced_asset_keys,
    effective_shot_key,
    extract_dialogue_turns,
    mentions_character_name,
    resolve_shot_frame_presence,
    storyboard_clip_bounds_ms,
)

_EDITORIAL_CUT_TAIL_RE = re.compile(
    r'[，,；;\s]*(?:硬切(?:至下镜|到[^。；\n]*)?|跳切|J-?cut|L-?cut|J切|L切|切至下镜|尾音未落切|动作落定切|没断就切黑|切黑时断声)\s*$',
    re.IGNORECASE,
)


class CompiledShotPrompts(Contract):
    """Compiled clean-room 3-part image & video prompts for a single shot or multi-shot `ClipPlan`."""

    shotId: str = Field(description='Target shot number or packed clip range label.')
    compileClipDurationMs: int = Field(description='Model clip duration requested in milliseconds.')
    editDurationMs: int = Field(description='Editing cut duration in milliseconds.')
    l1Block: str = Field(default='', description='Always empty in clean-room media prompts (no L1 meta leak).')
    l2Block: str = Field(description='Part 1: 【场景与落位】 / [Scene & Blocking].')
    l4ImageBlock: str = Field(description='Part 2 (image): Opening composition & framing.')
    l4VideoBlock: str = Field(description='Part 2 (video): 【镜头序列】 / [Shot Sequence].')
    l5RulesBlock: str = Field(description='Part 3 (video): 【声音要求】 / [Audio Direction].')
    imagePrompt: str = Field(description='Compiled clean-room first-frame image prompt.')
    videoPrompt: str = Field(description='Compiled clean-room 3-part video prompt.')
    referencedAssetRevisions: dict[str, int] = Field(
        default_factory=dict, description='Resolved @ID@vN revisions compiled into these prompts.'
    )


_DANGLING_EN_STOPWORDS = frozenset(
    {'a', 'an', 'the', 'of', 'in', 'on', 'at', 'to', 'with', 'from', 'for', 'by', 'and', 'or', 'as', 'beneath', 'under', 'over', 'into', 'onto'}
)


def _trim_at_clause_boundary(text: str, max_chars: int) -> str:
    """Trim `text` to `<= max_chars` cleanly at a clause/word boundary (never mid-word or on a dangling English preposition/article)."""
    s = (text or '').strip(' 。.;；，,、')
    if len(s) <= max_chars:
        return s
    head = s[:max_chars]
    cut_positions = [head.rfind(ch) for ch in ('。', '；', ';', '，', ',', '、', '.')]
    best = max(cut_positions)
    if best >= max(12, max_chars // 2):
        return head[:best].strip(' 。.;；，,、')
    sp = head.rfind(' ')
    if sp >= max(12, max_chars // 2):
        words = head[:sp].strip(' 。.;；，,、').split()
        while len(words) > 2 and words[-1].rstrip(',.;:').lower() in _DANGLING_EN_STOPWORDS:
            words.pop()
        return ' '.join(words).rstrip(' ,.;:')
    return head.rstrip(' 。.;；，,、')


def _explicit_state_overrides_for_shot(
    shot: Any,
    known_keys: Sequence[str] = (),
) -> dict[str, str]:
    """Extract explicit state overrides strictly from `shot` (clip entry shot), never hoisting later shots' transitions backward."""
    overrides: dict[str, str] = {}
    for sref in getattr(shot, 'subjectRefs', ()) or ():
        ak, parsed_st, _ = parse_entity_token(sref.assetKey, known_keys=known_keys)
        eff_st = (sref.stateKey or parsed_st or '').strip()
        if ak and eff_st:
            overrides.setdefault(ak, eff_st)
    env_ref = getattr(shot, 'environmentRef', None)
    if env_ref is not None:
        ak, parsed_st, _ = parse_entity_token(env_ref.assetKey, known_keys=known_keys)
        eff_st = (env_ref.stateKey or parsed_st or '').strip()
        if ak and eff_st:
            overrides.setdefault(ak, eff_st)
    for pref in getattr(shot, 'propStateRefs', ()) or ():
        ak, parsed_st, _ = parse_entity_token(pref.assetKey, known_keys=known_keys)
        eff_st = (pref.stateKey or parsed_st or '').strip()
        if ak and eff_st:
            overrides.setdefault(ak, eff_st)
    return overrides


def _compose_cinematic_shot_prose(
    sub_shot: Any,
    assets_by_key: dict[str, Any],
    *,
    locale: str = 'zh-CN',
) -> str:
    """Compose single-flow film-literature prose for `sub_shot` without mechanical repeated-subject semicolon glue."""
    is_en = locale == 'en-US'
    raw_prose = (getattr(sub_shot, 'shotProse', None) or '').strip()
    if raw_prose:
        expanded = strip_burned_in_text_prose(
            clean_and_expand_prose(raw_prose, assets_by_key, locale=locale),
            locale=locale,
        ).rstrip(' 。.')
        if expanded:
            return expanded

    ff_sub = strip_burned_in_text_prose(
        clean_and_expand_prose(
            getattr(sub_shot, 'firstFrame', None)
            or getattr(sub_shot, 'visualPrompt', None)
            or sub_shot.text.splitlines()[0],
            assets_by_key,
            locale=locale,
        ),
        locale=locale,
    ).rstrip(' 。.')
    act_sub = strip_burned_in_text_prose(
        clean_and_expand_prose(
            getattr(sub_shot, 'actionAndLanding', None)
            or getattr(sub_shot, 'motionPrompt', None)
            or '',
            assets_by_key,
            locale=locale,
        ),
        locale=locale,
    ).rstrip(' 。.')

    if not act_sub or act_sub == ff_sub:
        return ff_sub or act_sub
    if not ff_sub:
        return act_sub
    if ff_sub in act_sub:
        return act_sub
    if act_sub in ff_sub:
        return ff_sub

    merged_act = act_sub
    entity_names = sorted(
        {
            clean_visual_entity_name(str(a.name).strip(), kind=str(a.kind))
            for a in assets_by_key.values()
            if getattr(a, 'name', None)
        },
        key=len,
        reverse=True,
    )
    for nm in entity_names:
        if len(nm) >= 2 and ff_sub.startswith(nm) and merged_act.startswith(nm):
            tail = merged_act[len(nm) :].lstrip(' ，,')
            if tail and not tail.startswith(('的', '与', '和', '被', "'s")):
                merged_act = tail
                break

    sep = ', ' if is_en else '，'
    return f'{ff_sub}{sep}{merged_act}'


_EXTRA_VOICE = re.compile(
    r'叠字|叠字幕|字幕音效|字幕声|吆喝|应答声|附和声|口令声|哼笑|冷哼|冷笑|[轻冷讥]笑(?:出声|声|一声)|笑声|叹气(?:声)?|叹息声|'
    r'\b(?:subtitle cue|caption sound|chuckl\w*|laughter|laughs?|scoffs?|sighs?|grunts?|mutter\w*|shouted commands?|calls? out)\b',
    re.I,
)


def _drop_extra_voices(cue: str) -> str:
    def clean(match: re.Match[str]) -> str:
        clause = match[0]
        if not _EXTRA_VOICE.search(clause) or re.search(
            r'不发|禁止|禁加|禁额外|无声|没有|不得|\b(?:no|without|never|silent)\b', clause, re.I,
        ):
            return clause
        parts = re.split(r'(\s+and\s+|\s*&\s*|和|与|以及)', clause, flags=re.I)
        kept = ''
        for i in range(0, len(parts), 2):
            if not _EXTRA_VOICE.search(parts[i]):
                kept += (parts[i - 1] if kept else '') + parts[i]
        return kept

    return re.sub(r'[^，,。；;、.]+', clean, cue).strip(' ，,。.;；、')


def _clean_diegetic_sound_cue(raw_cue: str | None, assets_by_key: dict[str, Any], locale: str) -> str:
    if not raw_cue:
        return ''
    expanded = clean_and_expand_prose(raw_cue, assets_by_key, locale=locale)
    stripped = _EDITORIAL_CUT_TAIL_RE.sub('', expanded).strip(' ，,。.;；')
    hygienic = strip_non_diegetic_audio_and_subtitle_clauses(stripped, locale=locale)
    return _drop_extra_voices(hygienic)


def _format_inline_dialogue_turns(
    turns: Sequence[DialogueTurn],
    *,
    body_motion: str,
    locale: str,
) -> str:
    if not turns:
        return ''
    is_en = locale == 'en-US'
    clauses: list[str] = []
    cursor = 0
    for turn in turns:
        name = re.escape(turn.speakerName)
        words = re.escape(turn.text.strip())
        attributed = re.compile(
            rf'(?<!\w)@?{name}(?![A-Za-z0-9_])(?:-[A-Za-z0-9_-]+|-[\u4e00-\u9fff]{{1,20}}?态)?'
            r'\s*(?:[（(][^()（）]*[)）]\s*)?'
            r'(?:(?:says|said|asks|replies|continues|whispers|shouts|voiceover)(?: off-screen)?|'
            r'(?:低声|轻声|从画外|开口|续)?(?:说道|开口道|续道|道|说|问|喊道|喊|画外旁白))?'
            rf"""\s*[:：,，]?\s*(?:"{words}"|“{words}”|‘{words}’|'{words}'|「{words}」)"""
        ).search(body_motion, cursor)
        if attributed:
            cursor = attributed.end()
            continue
        tone_part = (
            (f' ({turn.emotionTone})' if is_en else f'（{turn.emotionTone}）')
            if turn.emotionTone
            else ''
        )
        if turn.deliveryMode == 'off_screen':
            if is_en:
                verb = 'continues' if turn.isContinuation else 'says'
                clauses.append(f'{turn.speakerName}{tone_part} {verb} off-screen: "{turn.text}"')
            else:
                verb = '从画外续道' if turn.isContinuation else '从画外开口道'
                clauses.append(f'{turn.speakerName}{tone_part}{verb}：“{turn.text}”')
        elif turn.deliveryMode == 'voiceover':
            clauses.append(
                f'{turn.speakerName}{tone_part} voiceover: "{turn.text}"' if is_en
                else f'{turn.speakerName}{tone_part}画外旁白：“{turn.text}”'
            )
        else:
            if is_en:
                verb = 'continues' if turn.isContinuation else 'says'
                clauses.append(f'{turn.speakerName}{tone_part} {verb}: "{turn.text}"')
            else:
                verb = '续道' if turn.isContinuation else '道'
                clauses.append(f'{turn.speakerName}{tone_part}{verb}：“{turn.text}”')

    return (' ; ' if is_en else '；').join(clauses)


def _placement_mentions(text, assets, attached):
    """Use an interior abbreviation only to place an already bound prop, never to add a reference."""
    bound = {}
    for key, match in visible_asset_mentions(text, assets):
        if assets[key].kind != 'prop':
            continue
        if key not in bound or not bound[key][0].startswith('@'):
            bound[key] = match
    for key in attached:
        asset = assets.get(key)
        if not asset or asset.kind != 'prop' or key in bound:
            continue
        span = SequenceMatcher(None, asset.name, text, autojunk=False).find_longest_match()
        token = text[span.b:span.b + span.size]
        if re.fullmatch(r'[\u3400-\u9fff]{3,}', token) and not any(
            token in other.name for k, other in assets.items() if k != key
        ):
            bound[key] = re.search(r'@?' + re.escape(token), text)
    return bound


def _opening_only(text: str, shot: Shot) -> str:
    """End a setup at the first repeated action clause, including after clip repacking."""
    actions = []
    for raw in (shot.shotProse, shot.actionAndLanding or shot.motionPrompt):
        if raw:
            text_body = raw.casefold().replace('@', '')
            opening = static_opening_frame(text_body)
            actions.append(text_body.removeprefix(opening) if opening != text_body else text_body)
    lines = []
    for line in text.splitlines():
        line = static_opening_frame(line)
        for part in re.finditer(r'[^，,。.;；:：!?！？]+', line):
            clause = part[0].strip().casefold().replace('@', '')
            if re.fullmatch(r'@\S+-\S+', part[0].strip()):
                continue
            if len(clause) < 4 or (' ' not in clause and not re.search(r'[\u3400-\u9fff]', clause)):
                continue
            if any(clause in action for action in actions):
                line = line[:part.start()].rstrip(' ，,。.;；:：')
                break
        if line:
            lines.append(line)
    return '\n'.join(lines)


def render_video_prompt(blocking: str, sequence: str, audio: str, style: str = '') -> str:
    """Keep the acoustic rules intact, spending spare capacity on optional styling last."""
    budget = 20000 - len(audio) - 4
    head = blocking[:max(0, budget - min(len(sequence), budget // 2))]
    body = f'{head}\n\n{sequence[:budget - len(head)]}\n\n{audio}'
    style = sanitize_clean_room_prompt(style.strip())
    return f'{style}\n{body}' if style and style not in body and len(style) + len(body) < 20000 else body


def compile_clip_prompts(
    plan: Any,
    clip: ClipPlan,
    *,
    locale: str = 'zh-CN',
    supported_video_durations_sec: Sequence[float] = (),
    premature_states: dict[str, set[tuple[str, str]]] | None = None,
    prop_locks: PropOpenings | None = None,
) -> CompiledShotPrompts:
    """Compile a Stage 3 `ClipPlan` (1..5 sub-shots) into clean-room 3-part prompts."""
    is_en = locale == 'en-US'
    assets_by_key = {a.key: a for a in (getattr(plan, 'assets', ()) or ())}
    live_revs = resolve_live_l2_revisions(plan, None)
    effective_state_map = resolve_state_effective_shot_map(plan)

    min_ms, max_ms = storyboard_clip_bounds_ms(plan)
    compile_clip_ms = (
        compute_compile_clip_duration_ms(
            clip.durationMs,
            min_clip_ms=min_ms,
            max_clip_ms=max_ms,
            supported_durations_sec=supported_video_durations_sec,
        )
        if supported_video_durations_sec
        else clip.compileClipDurationMs
    )

    pinned_revs: dict[str, int] = {}
    attached_set = set(clip.attachedReferenceKeys)
    first_shot = clip.shots[0]
    first_index = 1 + sum(len(sc.shots) for sc in plan.scenes[:clip.sceneIndex - 1])
    opens_scene = clip.clipKey == effective_shot_key(plan.scenes[clip.sceneIndex - 1].shots[0], first_index)
    eff_scene_id = clip.sceneId or getattr(first_shot, 'sceneId', None) or '1-1'
    clip_start_order = shot_order_tuple(first_shot.number, eff_scene_id)
    entry_explicit_states = _explicit_state_overrides_for_shot(first_shot, tuple(assets_by_key.keys()))

    def _gate_states(text: str, shot: Shot, shot_key: str) -> str:
        """Check rendered display tags too, including authored prose without structured refs."""
        order = shot_order_tuple(shot.number, eff_scene_id)
        if not order or '@' not in text:
            return text
        for (key, state), start in effective_state_map.items():
            asset = assets_by_key.get(key)
            if start <= order or asset is None:
                continue
            name = clean_visual_entity_name(asset.name, kind=asset.kind)
            prefix = f'@{name}-'
            if prefix.casefold() not in text.casefold():
                continue
            future, _, _ = resolve_entity_state_tag(
                asset, shot_id=shot.number, scene_id=eff_scene_id, explicit_key=state,
                effective_map=effective_state_map, max_effective_order=start,
                assets_by_key=assets_by_key, locale=locale,
            )
            current, _, _ = resolve_entity_state_tag(
                asset, shot_id=shot.number, scene_id=eff_scene_id,
                explicit_key=_explicit_state_overrides_for_shot(shot, tuple(assets_by_key)).get(key),
                effective_map=effective_state_map, assets_by_key=assets_by_key, locale=locale,
            )
            aliases = {future, prefix + state}
            if not is_en and not state.endswith(('态', '场景')):
                aliases.add(prefix + state + '态')
            for tag in sorted(aliases, key=len, reverse=True):
                if tag.casefold() == current.casefold():
                    continue
                boundary = r'(?![A-Za-z0-9_-])' if tag.endswith(('态', '场景')) else r'(?![\w-])'
                text, count = re.subn(re.escape(tag) + boundary, lambda _: current, text, flags=re.IGNORECASE)
                if count and premature_states is not None:
                    premature_states.setdefault(shot_key, set()).add((key, state))
        return text

    scene_tags: list[str] = []
    scene_env_notes: list[str] = []
    scene_landmarks: list[str] = []
    char_tags: list[str] = []
    prop_tags: dict[str, str] = {}

    for rkey in clip.participatingEntityKeys:
        asset = assets_by_key.get(rkey)
        if asset is None:
            continue
        pinned_revs[rkey] = live_revs.get(rkey, max(1, int(getattr(asset, 'revision', 1) or 1)))
        tag_ref, state_delta, is_non_default = resolve_entity_state_tag(
            asset,
            shot_id=first_shot.number,
            scene_id=eff_scene_id,
            explicit_key=entry_explicit_states.get(rkey),
            effective_map=effective_state_map,
            max_effective_order=clip_start_order,
            assets_by_key=assets_by_key,
            locale=locale,
        )
        is_attached = rkey in attached_set
        if asset.kind == 'scene':
            scene_tags.append(tag_ref)
            if state_delta:
                compact_env = sanitize_visual_state_snapshot(state_delta, locale=locale)
                if compact_env and compact_env not in scene_env_notes:
                    scene_env_notes.append(_trim_at_clause_boundary(compact_env, 76))
            topo = clean_and_expand_prose(getattr(asset, 'spatialTopology', '') or '', assets_by_key, locale=locale).strip(' 。.;；')
            if topo and topo not in scene_landmarks:
                scene_landmarks.append(_trim_at_clause_boundary(topo, 84))
            continue

        note_bits: list[str] = []
        note_limit = 76 if is_en else 48
        if is_non_default and state_delta:
            compact_delta = sanitize_visual_state_snapshot(state_delta, locale=locale)
            if compact_delta:
                if is_attached and len(compact_delta) > note_limit:
                    compact_delta = _trim_at_clause_boundary(compact_delta, note_limit)
                note_bits.append(compact_delta)
        elif asset.kind == 'prop' and state_delta:
            compact_base_prop = sanitize_visual_state_snapshot(state_delta, locale=locale)
            if compact_base_prop:
                note_bits.append(_trim_at_clause_boundary(compact_base_prop, note_limit))

        if not is_attached and not note_bits:
            disamb = concise_entity_disambiguation(asset, assets_by_key, locale=locale, max_chars=36)
            if disamb:
                note_bits.append(disamb)

        if note_bits:
            sep = '; ' if is_en else '；'
            rendered_tag = f'{tag_ref} ({sep.join(note_bits)})' if is_en else f'{tag_ref}（{sep.join(note_bits)}）'
        else:
            rendered_tag = tag_ref

        if asset.kind == 'character':
            char_tags.append(rendered_tag)
        elif (
            not is_attached or not first_shot.beatGroupId or not first_shot.shotProse
            or (entry_explicit_states.get(rkey) == 'initial' and opens_scene)
        ):
            prop_tags[rkey] = rendered_tag

    if not scene_tags and clip.sceneTitle:
        clean_sc_title = clean_visual_entity_name(
            clean_and_expand_prose(clip.sceneTitle, assets_by_key, locale=locale),
            kind='scene',
        )
        if clean_sc_title:
            base_lbl = 'base-set' if is_en else '基础场景'
            scene_tags.append(f'@{clean_sc_title}-{base_lbl}')

    opening_ff = strip_burned_in_text_prose(
        clean_and_expand_prose(
            static_opening_frame(first_shot.firstFrame or first_shot.visualPrompt, first_shot.shotProse),
            assets_by_key,
            locale=locale,
        ),
        locale=locale,
    ).rstrip(' 。.')
    opening_ff = _opening_only(opening_ff, first_shot)
    opening_blocking_pos = clean_and_expand_prose(
        _opening_only(first_shot.blockingPosition or '', first_shot),
        assets_by_key,
        locale=locale,
    ).strip(' 。.;；')
    opening_facing = clean_and_expand_prose(
        _opening_only(first_shot.facingDirection or '', first_shot),
        assets_by_key,
        locale=locale,
    ).strip(' 。.;；')

    in_frame_names = [
        str(assets_by_key[k].name).strip()
        for k in clip.inFrameCharacterKeys
        if k in assets_by_key
    ]
    off_frame_names = [
        str(assets_by_key[k].name).strip()
        for k in clip.offFrameCharacterKeys
        if k in assets_by_key
    ]

    unified_lighting = ''
    for sh in clip.shots:
        lt_raw = (getattr(sh, 'lighting', None) or '').strip()
        if lt_raw:
            unified_lighting = clean_and_expand_prose(lt_raw, assets_by_key, locale=locale).rstrip(' 。.')
            break

    scene_anchor_bits: list[str] = []
    if scene_tags:
        scene_anchor_bits.append(', '.join(scene_tags) if is_en else '、'.join(scene_tags))
    if scene_env_notes and opens_scene:
        scene_anchor_bits.append(', '.join(scene_env_notes) if is_en else '，'.join(scene_env_notes))
    if scene_landmarks and opens_scene:
        scene_anchor_bits.append(
            f"landmarks: {'; '.join(scene_landmarks)}" if is_en else f"空间结构：{'；'.join(scene_landmarks)}"
        )
    if unified_lighting:
        scene_anchor_bits.append(
            f'unified lighting: {unified_lighting}' if is_en else f'统一光色：{unified_lighting}'
        )

    cast_blocking_bits: list[str] = []
    if char_tags:
        cast_blocking_bits.append(
            f"Cast blocking: {', '.join(char_tags)}" if is_en else f"人物落位：{'、'.join(char_tags)}"
        )
    direct_blocking_raw = _opening_only((first_shot.clipSceneBlocking or '').strip(), first_shot)
    if opening_blocking_pos:
        pos_clause = (
            f'{opening_blocking_pos}; {opening_facing}'
            if (is_en and opening_facing)
            else f'{opening_blocking_pos}，{opening_facing}'
            if opening_facing
            else opening_blocking_pos
        )
        cast_blocking_bits.append(
            f'In-frame & zones: {pos_clause}' if is_en else f'已在画内：{pos_clause}'
        )
    elif in_frame_names and opening_ff:
        names_txt = (', ' if is_en else '、').join(in_frame_names)
        in_clause = (
            opening_ff
            if all(nm in opening_ff for nm in in_frame_names[:1])
            else (f'{names_txt} — {opening_ff}' if is_en else f'{names_txt}，{opening_ff}')
        )
        if opening_facing:
            in_clause = f'{in_clause}; {opening_facing}' if is_en else f'{in_clause}，{opening_facing}'
        cast_blocking_bits.append(
            f'In-frame: {in_clause}' if is_en else f'已在画内：{in_clause}'
        )
    elif opening_ff:
        cast_blocking_bits.append(
            f'In-frame: {opening_ff}' if is_en else f'已在画内：{opening_ff}'
        )
    if off_frame_names:
        off_txt = (', ' if is_en else '、').join(off_frame_names)
        cast_blocking_bits.append(
            f'Off-frame: {off_txt} starts off-camera' if is_en else f'位于画外：{off_txt}起幅暂在画外'
        )
    embedded = _placement_mentions('；'.join(cast_blocking_bits), assets_by_key, attached_set) if prop_tags else {}
    extra_props = [tag for key, tag in prop_tags.items() if key not in embedded]
    if extra_props:
        cast_blocking_bits.append(
            f"Key props: {', '.join(extra_props)}" if is_en else f"关键道具：{'、'.join(extra_props)}"
        )

    if direct_blocking_raw:
        expanded_direct_blocking = strip_burned_in_text_prose(
            clean_and_expand_prose(direct_blocking_raw, assets_by_key, locale=locale),
            locale=locale,
        ).strip()
        if is_en:
            cleaned_body = re.sub(r'^\[Scene\s*&\s*Blocking\]\s*', '', expanded_direct_blocking, flags=re.IGNORECASE).strip()
            scene_blocking_block = f'[Scene & Blocking] {cleaned_body}'
        else:
            cleaned_body = re.sub(r'^【场景与落位】\s*', '', expanded_direct_blocking).strip()
            scene_blocking_block = f'【场景与落位】{cleaned_body}'
    elif is_en:
        p1_str = '; '.join(scene_anchor_bits) + '.' if scene_anchor_bits else ''
        p2_str = '. '.join(cast_blocking_bits) + '.' if cast_blocking_bits else ''
        joined_p12 = ' '.join(p for p in (p1_str, p2_str) if p)
        scene_blocking_block = f'[Scene & Blocking] {joined_p12}'.strip()
    else:
        p1_str = '；'.join(scene_anchor_bits) + '。' if scene_anchor_bits else ''
        p2_str = '；'.join(cast_blocking_bits) + '。' if cast_blocking_bits else ''
        scene_blocking_block = '【场景与落位】' + p1_str + (f'\n{p2_str}' if (p1_str and p2_str) else p2_str)

    for later_key, later in zip(clip.subShotKeys[1:], clip.shots[1:]):
        if later.shotProse or not later.clipSceneBlocking or later.beatGroupId == first_shot.beatGroupId:
            continue
        placement = re.sub(r'^(?:\[Scene\s*&\s*Blocking\]|【场景与落位】)\s*', '', later.clipSceneBlocking, flags=re.I)
        placement = strip_burned_in_text_prose(clean_and_expand_prose(placement, assets_by_key, locale=locale), locale=locale)
        placement = _opening_only(placement, later)
        if any(visible_asset_mentions(placement, assets_by_key)):
            continue
        if placement and placement not in scene_blocking_block:
            scene_blocking_block += '\n' + _gate_states(placement, later, later_key)
    if prop_locks is None:
        prop_locks, _ = prop_continuity(plan, locale=locale)
    opening = prop_locks.get(clip.clipKey, {})
    bound = _placement_mentions(scene_blocking_block, assets_by_key, attached_set)
    for key, match in sorted(bound.items(), key=lambda pair: pair[1].start(), reverse=True):
        if match[0].startswith('@') and match[0][1:] == assets_by_key[key].name:
            continue
        tag = prop_tags.get(key) if not direct_blocking_raw and key in embedded else None
        if not tag and key not in attached_set:
            continue
        name = clean_visual_entity_name(assets_by_key[key].name, kind='prop')
        before = scene_blocking_block[:match.start()]
        if name.endswith(match[0]) and re.fullmatch(r'[\u3400-\u9fff]+', name):
            for width in range(len(name) - len(match[0]) - 1, 0, -1):
                if before.endswith(name[:width]):
                    before = before[:-width].removesuffix('@')
                    break
        scene_blocking_block = before + (tag or '@' + name) + scene_blocking_block[match.end():]
    missing_tags: list[str] = []
    entry_keys = set(collect_shot_referenced_asset_keys(first_shot, known_asset_keys=assets_by_key))
    for key in clip.attachedReferenceKeys:
        prop = assets_by_key.get(key)
        if prop is None or prop.kind != 'prop' or key in bound:
            continue
        name = clean_visual_entity_name(prop.name, kind='prop')
        prior = opening.get(key) if key in entry_keys else None
        detail = clean_and_expand_prose(static_placement(prior), assets_by_key, locale=locale) if prior else ''
        if not detail:
            missing_tags.append('@' + name)
            continue
        mention = _placement_mentions(detail, assets_by_key, (key,)).get(key)
        placement = (detail[:mention.start()] + '@' + name + detail[mention.end():] if mention
                     else f'@{name} {detail}')
        scene_blocking_block += '\n' + placement
    if missing_tags:
        scene_blocking_block += ('\nKey props: ' + ', '.join(missing_tags) if is_en else '\n关键道具：' + '、'.join(missing_tags))
    scene_blocking_block = sanitize_clean_room_prompt(
        dedupe_expanded_entity_mentions(scene_blocking_block, assets_by_key.values())
    )

    scene_blocking_block = _gate_states(scene_blocking_block, first_shot, clip.clipKey)
    shot_lines: list[str] = []
    sound_cues: list[str] = []
    vocal_stress_cues: list[str] = []

    for idx, sub_shot in enumerate(clip.shots, 1):
        sub_key = clip.subShotKeys[idx - 1]
        sec_label = f'{sub_shot.durationMs / 1000:.3f}'.rstrip('0').rstrip('.') + 's'

        framing = clean_and_expand_prose(
            getattr(sub_shot, 'shotSizeAndAngle', None) or getattr(sub_shot, 'shotSize', None) or '',
            assets_by_key,
            locale=locale,
        ).rstrip(' 。.,，')
        if not framing:
            framing = 'Medium shot, eye-level' if is_en else '中景·平视'

        cam_move_raw = (getattr(sub_shot, 'cameraMove', None) or '').strip()
        if not cam_move_raw or cam_move_raw in {'固定', '锁机位', '固定机位', 'static', 'fixed', 'Fixed'}:
            cam_move = 'fixed camera' if is_en else '固定机位'
        else:
            cam_move = clean_and_expand_prose(cam_move_raw, assets_by_key, locale=locale).rstrip(' 。.')

        body_motion = _compose_cinematic_shot_prose(sub_shot, assets_by_key, locale=locale)
        turns = extract_dialogue_turns(sub_shot, assets_by_key, locale=locale)
        if turns:
            turns = [
                turn.model_copy(update={'emotionTone': _drop_extra_voices(turn.emotionTone) or None})
                if turn.emotionTone else turn for turn in turns
            ]
            body_motion = re.sub(
                r'“[^”]*”|「[^」]*」|"[^"]*"|(?P<voice>[轻冷讥]笑(?:出声|一声)|笑出声|冷哼一声|'
                r'\b(?:chuckles?|scoffs?|laughs?)\b(?: (?:aloud|softly|coldly))?)',
                lambda m: ('smirks' if is_en else '抿唇') if m.lastgroup else m[0],
                body_motion, flags=re.I,
            )
        inline_dlg = _format_inline_dialogue_turns(
            turns,
            body_motion=body_motion,
            locale=locale,
        )

        scue = _clean_diegetic_sound_cue(
            getattr(sub_shot, 'soundAndEdit', None) or getattr(sub_shot, 'soundCue', None),
            assets_by_key,
            locale,
        )
        scue = _gate_states(scue, sub_shot, sub_key)
        if scue and scue not in sound_cues:
            sound_cues.append(scue)
        for t in turns:
            if t.emotionTone:
                stress = (
                    f"{t.speakerName} ({t.emotionTone})"
                    if is_en
                    else f"{t.speakerName}（{t.emotionTone}）"
                )
                if stress not in vocal_stress_cues:
                    vocal_stress_cues.append(stress)

        if inline_dlg:
            body_motion = f'{body_motion}, {inline_dlg}' if is_en else f'{body_motion}，{inline_dlg}'

        if not body_motion.endswith(tuple('”」"！？!?。.')):
            body_motion += '.' if is_en else '。'
        if is_en:
            shot_line = f'Shot {idx} (~{sec_label}): {framing}, {cam_move}. {body_motion}'
        else:
            shot_line = f'镜头 {idx}（约{sec_label}）：{framing}，{cam_move}。{body_motion}'
        shot_lines.append(_gate_states(shot_line, sub_shot, sub_key))

    shot_sequence_header = '[Shot Sequence]' if is_en else '【镜头序列】'
    shot_sequence_block = sanitize_clean_room_prompt(
        dedupe_expanded_entity_mentions(
            shot_sequence_header + '\n' + '\n'.join(shot_lines),
            assets_by_key.values(),
        )
    )

    first_framing = clean_and_expand_prose(
        getattr(first_shot, 'shotSizeAndAngle', None) or ('Medium shot, eye-level' if is_en else '中景·平视'),
        assets_by_key,
        locale=locale,
    )
    first_framing = re.split(r'→|->|\bto\b', first_framing, maxsplit=1)[0].strip(' -')
    first_light = clean_and_expand_prose(first_shot.lighting or '', assets_by_key, locale=locale)
    style = getattr(plan, 'style', None)
    terms = STYLE_PHOTOGRAPHIC_TERMS_EN if is_en else STYLE_PHOTOGRAPHIC_TERMS
    medium = style.stylePrompt.strip() if style else ''
    if not medium and style and style.stylePreset not in {'none', 'custom'}:
        medium = (', ' if is_en else '，').join(terms.get(style.stylePreset, ()))
    opening = ('. ' if is_en else '。').join(filter(None, (medium, first_framing, opening_ff, first_light)))
    image_seq_block = sanitize_clean_room_prompt(
        f'[Opening Frame] {opening}. No subtitles, text overlays or watermarks.'
        if is_en else f'【起幅画面】{opening}。无烧录字幕、无文字叠加、无水印。'
    )

    image_seq_block = _gate_states(image_seq_block, first_shot, clip.clipKey)

    offscreen = False
    on_screen = False
    actual_speaker_keys: set[str] = set()
    actual_speaker_aliases: set[str] = set()
    for sh in clip.shots:
        for turn in extract_dialogue_turns(sh, assets_by_key, locale=locale):
            offscreen |= turn.deliveryMode != 'on_screen'
            on_screen |= turn.deliveryMode == 'on_screen'
            spk_key = strip_at_prefix(getattr(turn, 'speakerKey', None) or '', assets_by_key)
            if spk_key:
                actual_speaker_keys.add(spk_key)
            spk_name = (getattr(turn, 'speakerName', None) or '').strip()
            if spk_name:
                actual_speaker_aliases.add(spk_name.casefold())
                for part in re.split(r'[·・\s]+', spk_name):
                    if len(part) >= 2:
                        actual_speaker_aliases.add(part.casefold())
    clip_has_spoken_dialogue = on_screen or offscreen
    non_speaking_aliases: set[str] = set()
    for ak, asset in assets_by_key.items():
        if getattr(asset, 'kind', None) != 'character' or ak in actual_speaker_keys:
            continue
        aname = str(getattr(asset, 'name', '') or '').strip()
        if not aname:
            continue
        if aname.casefold() not in actual_speaker_aliases:
            non_speaking_aliases.add(aname.casefold())
        for part in re.split(r'[·・\s]+', aname):
            clean_part = part.strip('.,')
            if (
                not part.endswith('.')
                and len(clean_part) >= 2
                and clean_part.casefold() not in actual_speaker_aliases
            ):
                non_speaking_aliases.add(clean_part.casefold())

    def _split_top_level_clauses(text: str, sep_chars: str) -> list[str]:
        parts: list[str] = []
        buf: list[str] = []
        depth = 0
        for ch in text:
            if ch in '（(':
                depth += 1
            elif ch in '）)':
                depth = max(0, depth - 1)
            if depth == 0 and ch in sep_chars:
                item = ''.join(buf).strip()
                if item:
                    parts.append(item)
                buf = []
            else:
                buf.append(ch)
        tail = ''.join(buf).strip()
        if tail:
            parts.append(tail)
        return parts

    def _prune_non_speaking_vocal_tail(body: str, *, en_mode: bool) -> str:
        label_pat = r'(vocal\s+texture\s*:\s*)(.*)$' if en_mode else r'(人声(?:质感)?\s*[：:]\s*)(.*)$'
        m = re.search(label_pat, body, flags=re.IGNORECASE)
        if not m:
            return body
        prefix = body[: m.start()].rstrip(' ;,；，。')
        lbl = m.group(1)
        val = m.group(2).strip(' ;,；，。.')
        vocal: list[str] = []
        other: list[str] = []
        for idx, clause in enumerate(_split_top_level_clauses(val, '，,、；;')):
            if re.fullmatch(r'(?:none|n/a|silent|无|无对白|无人声)', clause, flags=re.IGNORECASE):
                continue
            if any(mentions_character_name(clause, alias) for alias in actual_speaker_aliases):
                vocal.append(clause)
            elif any(mentions_character_name(clause, alias) for alias in non_speaking_aliases):
                continue
            elif idx:
                other.append(clause)
            elif clip_has_spoken_dialogue:
                vocal.append(clause)
        if not vocal:
            vocal = vocal_stress_cues[:3]
        parts = [prefix, *other]
        if vocal:
            parts.append(lbl + (', ' if en_mode else '、').join(vocal))
        return ('; ' if en_mode else '；').join(part for part in parts if part)

    audio_parts: list[str] = []
    for sub_key, sh in zip(clip.subShotKeys, clip.shots):
        if not sh.clipAudioDirection:
            continue
        expanded = clean_and_expand_prose(sh.clipAudioDirection, assets_by_key, locale=locale)
        header = (
            r'^(?:\[Audio\s+Direction\]\s*)?(?:No\s+BGM,\s*no\s+burned-in\s+subtitles[;:,.\s]*)?'
            if is_en else r'^(?:【声音要求】\s*)?(?:禁\s*BGM[、,，]?\s*禁字幕[；;。，,\s]*)?'
        )
        stripped = re.sub(header, '', expanded, flags=re.I).strip(' ;,.；，。')
        body = _prune_non_speaking_vocal_tail(stripped, en_mode=is_en)
        body = strip_non_diegetic_audio_and_subtitle_clauses(body, locale=locale).strip(' ;,.；，。')
        body = _gate_states(_drop_extra_voices(body), sh, sub_key)
        if body and body not in audio_parts:
            audio_parts.append(body)
    if not audio_parts:
        audio_parts.extend(sound_cues)
    if not audio_parts:
        audio_parts.append('natural room tone and crisp physical contact Foley' if is_en else '保留真实空间环境底噪与动作接触拟音')
    if vocal_stress_cues and not any(
        re.search(r'vocal\s+texture|voice\s+quality|delivery|stress|人声(?:质感|[：:])|重音|语速|声线|声压', part, re.I)
        for part in audio_parts
    ):
        audio_parts.append(
            'vocal texture: ' + ', '.join(vocal_stress_cues[:3])
            if is_en else '人声质感：' + '、'.join(vocal_stress_cues[:3])
        )
    visible_cast = bool(clip.inFrameCharacterKeys) or any(
        sh.subjectRefs or sh.counterpartRefs or sh.characterKeys
        or getattr(assets_by_key.get(strip_at_prefix(sh.dominantSubjectKey, assets_by_key)), 'kind', '') == 'character'
        for sh in clip.shots
    )
    if is_en:
        header = '[Audio Direction] No BGM, no burned-in subtitles; '
        sep, stop = '; ', '.'
        gate = 'No human voices. Ambience and physical Foley only'
        if clip_has_spoken_dialogue:
            gate = 'Only the named speaker delivers each scripted line once'
            if on_screen:
                gate = 'Listeners and anyone in a silent shot keep their lips closed. ' + gate
            if offscreen and visible_cast:
                gate += '. During voice-over or off-screen lines everyone on screen keeps their lips closed, without lip-sync'
        elif visible_cast:
            gate = 'Everyone keeps their lips closed. Ambience and physical Foley only'
        gate += '. No extra voices, laughter, scoffs, sighs or commands'
    else:
        header = '【声音要求】禁 BGM、禁字幕；'
        sep, stop = '；', '。'
        gate = '无人声，仅保留环境声与动作拟音'
        if clip_has_spoken_dialogue:
            gate = '仅指定发言者逐字说原台词一次'
            if on_screen:
                gate = '无对白镜头及画内听者全程闭唇不发声，' + gate
            if offscreen and visible_cast:
                gate += '，独白或画外音期间画内人物全程闭唇，不张口配口型'
        elif visible_cast:
            gate = '全程闭唇不发声，仅保留环境声与动作拟音'
        gate += '，禁额外笑声、冷哼、叹气或口令词'

    ambience = sanitize_clean_room_prompt(
        dedupe_expanded_entity_mentions(sep.join(audio_parts), assets_by_key.values())
    )[:4000].rstrip(' ;；')
    audio_direction_block = header + (ambience + sep if ambience else '') + gate + stop
    image_prompt = image_seq_block[:20000]
    video_prompt = render_video_prompt(scene_blocking_block, shot_sequence_block, audio_direction_block)

    return CompiledShotPrompts(
        shotId=clip.clipLabel,
        compileClipDurationMs=compile_clip_ms,
        editDurationMs=clip.durationMs,
        l1Block='',
        l2Block=scene_blocking_block,
        l4ImageBlock=image_seq_block,
        l4VideoBlock=shot_sequence_block,
        l5RulesBlock=audio_direction_block,
        imagePrompt=image_prompt,
        videoPrompt=video_prompt,
        referencedAssetRevisions=pinned_revs,
    )


def compile_shot_prompts(
    plan: Any,
    shot: Shot,
    *,
    attached_reference_keys: AbstractSet[str] | None = None,
    scene_id: str | None = None,
    scene_title: str = '',
    locale: str = 'zh-CN',
    supported_video_durations_sec: tuple[float, ...] | list[float] = (),
) -> CompiledShotPrompts:
    """Compile a single `Shot` through the exact same canonical Stage 4 3-part clean-room compiler."""
    assets_by_key = {a.key: a for a in (getattr(plan, 'assets', ()) or ())}
    min_ms, max_ms = storyboard_clip_bounds_ms(plan)
    candidates = [
        (scene_index, member)
        for scene_index, scene in enumerate(plan.scenes, 1) for member in scene.shots
    ]
    matches = [
        (i, index) for i, (index, member) in enumerate(candidates, 1)
        if member is shot or (shot.shotKey and member.shotKey == shot.shotKey)
    ]
    if not matches:
        matches = [
            (i, index) for i, (index, member) in enumerate(candidates, 1)
            if (not scene_id or plan.scenes[index - 1].sceneId == scene_id) and member == shot
        ]
    ordinal, scene_index = matches[0] if len(matches) == 1 else (len(candidates) + 1, 1)
    shot_key = effective_shot_key(shot, ordinal)
    eff_scene_id = scene_id or plan.scenes[scene_index - 1].sceneId or f"{getattr(plan, 'episodeId', 1)}-{scene_index}"
    if shot.beatGroupId and (shot.clipSceneBlocking or shot.clipAudioDirection):
        group_sizes = Counter(
            sibling.beatGroupId for sibling in plan.scenes[scene_index - 1].shots if sibling.beatGroupId
        )
        shot, = scoped_clip_shots((shot,), group_sizes)

    participating = [
        k for k in collect_shot_referenced_asset_keys(shot, known_asset_keys=assets_by_key.keys())
        if k in assets_by_key
    ]
    participating.extend(sorted(visible_shot_assets(shot, assets_by_key).difference(participating)))
    if attached_reference_keys is not None:
        attached = tuple(k for k in participating if k in attached_reference_keys)
    else:
        attached = tuple(
            k for k in participating
            if assets_by_key[k].kind in {'character', 'scene'} or getattr(assets_by_key[k], 'existingAsset', None) is not None
        )
    attached_set = set(attached)
    unattached = tuple(k for k in participating if k not in attached_set)
    participating_chars = [k for k in participating if assets_by_key[k].kind == 'character']
    in_frame, off_frame = resolve_shot_frame_presence(shot, participating_chars, assets_by_key)

    single_clip = ClipPlan(
        clipIndex=1,
        clipKey=shot_key,
        clipLabel=shot.number,
        sceneIndex=scene_index,
        sceneId=eff_scene_id,
        sceneTitle=scene_title,
        shots=(shot,),
        subShotKeys=(shot_key,),
        subShotNumbers=(shot.number,),
        durationMs=shot.durationMs,
        compileClipDurationMs=compute_compile_clip_duration_ms(
            shot.durationMs,
            min_clip_ms=min_ms,
            max_clip_ms=max_ms,
            supported_durations_sec=supported_video_durations_sec,
        ),
        participatingEntityKeys=tuple(participating),
        attachedReferenceKeys=attached,
        droppedReferenceKeys=(),
        unattachedEntityKeys=unattached,
        inFrameCharacterKeys=in_frame,
        offFrameCharacterKeys=off_frame,
        isPackedMultiShot=False,
    )
    return compile_clip_prompts(
        plan,
        single_clip,
        locale=locale,
        supported_video_durations_sec=supported_video_durations_sec,
    )


_RAW_INTERNAL_AT_ID_LEAK_RE = re.compile(
    r'@(?:(?:char|scene|prop)_[A-Za-z0-9_@:-]+|unregistered:[^\s,，。；;：:()（）]+)',
    re.IGNORECASE,
)
_BODY_MUSIC_CONTRADICTION_RE = re.compile(
    r'(?:背景音乐|配乐|音乐骤停|压在音乐上|音乐渐[强弱]|音乐[起停]|\bbackground\s+music\b|\bmusical\s+score\b|\bBGM\b)',
    re.IGNORECASE,
)
_BODY_SUBTITLE_CONTRADICTION_RE = re.compile(
    r'(?:弹出[^，,；;。]{0,12}字幕|压上[^，,；;。]{0,12}字幕|字幕条|时间字幕|字幕定格|字幕音效|'
    r'叠入[^，,；;。]{0,12}(?:字幕|角标|花字)|\b(?:title\s+card\s+pops?|subtitle\s+appears?)\b)',
    re.IGNORECASE,
)
_SCENE_PREFIX_LEAK_RE = re.compile(
    r'@(?:场\s*\d+|第\s*[0-9一二三四五六七八九十]+\s*场|Scene\s+\d+)',
    re.IGNORECASE,
)
_ADJACENT_STUTTER_LEAK_RE = re.compile(r'([\u4e00-\u9fff]{1,8}们)\s*们')


def lint_clean_room_prompt_leaks(
    prompt_text: str,
    *,
    plan: Any | None = None,
    shots: Sequence[Any] = (),
) -> tuple[str, ...]:
    """Return a tuple of leaked director/methodology tokens, scene-prefix leaks, stutters, or audio/subtitle contradictions (`()` == clean)."""
    if not prompt_text:
        return ()
    leaks: list[str] = []
    for meta_word in CLEAN_ROOM_PROMPT_META_WORDS:
        if meta_word and meta_word in prompt_text and meta_word not in leaks:
            leaks.append(meta_word)
    for m_raw in _RAW_INTERNAL_AT_ID_LEAK_RE.finditer(prompt_text):
        tok = m_raw.group(0)
        if tok not in leaks:
            leaks.append(tok)
    for m_sc in _SCENE_PREFIX_LEAK_RE.finditer(prompt_text):
        tag = f'scenePrefixLeak:{m_sc.group(0)}'
        if tag not in leaks:
            leaks.append(tag)
    for m_st in _ADJACENT_STUTTER_LEAK_RE.finditer(prompt_text):
        tag = f'adjacentStutter:{m_st.group(0)}'
        if tag not in leaks:
            leaks.append(tag)

    body_for_contradiction = (
        prompt_text.replace('禁 BGM、禁字幕；', '')
        .replace('禁 BGM、禁字幕。', '')
        .replace('禁 BGM、禁字幕', '')
        .replace('No BGM, no burned-in subtitles;', '')
        .replace('No BGM, no burned-in subtitles.', '')
        .replace('No BGM, no burned-in subtitles', '')
        .replace('无烧录字幕、无文字叠加、无水印', '')
        .replace('without subtitles, text overlays, or watermarks', '')
    )
    for m_mus in _BODY_MUSIC_CONTRADICTION_RE.finditer(body_for_contradiction):
        tag = f'audioContradiction:{m_mus.group(0)}'
        if tag not in leaks:
            leaks.append(tag)
    for m_sub in _BODY_SUBTITLE_CONTRADICTION_RE.finditer(body_for_contradiction):
        tag = f'subtitleContradiction:{m_sub.group(0)}'
        if tag not in leaks:
            leaks.append(tag)

    asset_names = {
        str(getattr(a, 'name', '')).strip().lower()
        for a in (getattr(plan, 'assets', ()) or ())
        if getattr(a, 'name', None)
    } if plan is not None else set()

    if plan is not None:
        for polarity in (
            getattr(plan, 'visualMotifPolarity', None),
            getattr(getattr(plan, 'l1Constitution', None), 'visualMotifPolarity', None),
        ):
            pol_str = (polarity or '').strip()
            if len(pol_str) >= 4 and pol_str in prompt_text and f'visualMotifPolarity:{pol_str}' not in leaks:
                leaks.append(f'visualMotifPolarity:{pol_str}')

    for sh in shots:
        ftag = getattr(sh, 'foreshadowingTag', None)
        if ftag is not None:
            pid = (getattr(ftag, 'pairId', '') or '').strip()
            if pid and pid.lower() not in asset_names and pid in prompt_text and f'foreshadowingPairId:{pid}' not in leaks:
                leaks.append(f'foreshadowingPairId:{pid}')

    return tuple(leaks)
