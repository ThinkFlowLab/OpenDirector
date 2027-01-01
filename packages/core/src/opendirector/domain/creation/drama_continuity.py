"""Track the physical location of each registered object through a storyboard."""
from __future__ import annotations

import re
from itertools import count
from typing import Any, Literal

from pydantic import Field

from .base import Contract
from .drama_registry import resolve_at_entity_tokens, strip_at_prefix, visible_asset_mentions


class PropTransition(Contract):
    """The result of a physical move during a shot, effective at the next opening."""

    assetKey: str = Field(min_length=1, max_length=120, description='Registered moving object ID.')
    location: Literal['held', 'ground', 'removed', 'installed', 'placed'] = Field(
        description='Physical location after the move.'
    )
    holderRef: str | None = Field(
        default=None, min_length=1, max_length=120, exclude_if=lambda value: value is None,
        description='Registered character ID for a held object.',
    )
    detail: str | None = Field(
        default=None, max_length=300, exclude_if=lambda value: value is None,
        description='Visible placement after the move, including the exposed surface if removed.',
    )


def _position_cue(left: str, right: str) -> tuple[str, bool] | None:
    """One explicit relation next to one object, never a general action parser."""
    if left.endswith(('进', '入', 'into')):
        return None
    if right.startswith('塞进'):
        return 'placed', True
    if left.endswith('drops') or right.startswith(('falls ', 'rolls to ', '滚到', '滚落', '落地')):
        return 'ground', True
    if re.search(r'捡起|拾起|\bpicks up\b', left):
        return 'held', True
    if left.endswith(('摘下', 'removes')):
        return 'removed', True
    if left.endswith(('挂回', 'reattaches')):
        return 'installed', True
    if re.search(r'抱紧|手里|怀[里中]|\bholds\b', left) or right.startswith('held by '):
        return 'held', False
    if re.search(r'挂着|挂在|\bhang(?:s|ing)\b', left + ' ' + right):
        return 'installed', False
    if right.startswith('从') and '滚落' in right:
        return 'ground', True
    if right.startswith(('在地上', '躺在地')) or re.search(r'脚[边下]|\bon the (floor|ground)\b', left + ' ' + right):
        return 'ground', False
    return None


def _evidence(text, assets):
    """Narrow independent evidence for L5. Quoted, ambiguous and negated claims are ignored."""
    text = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"', '。', text)
    for clause in re.split(r'[，,。；;！？!?.\n]', resolve_at_entity_tokens(text, assets, fallback_unknown=False)):
        if re.search(r'不在|未曾|没有|不再|\b(?:not|never|no longer)\b', clause, re.I):
            continue
        props = [(key, m) for key, m in visible_asset_mentions(clause, assets) if assets[key].kind == 'prop']
        if len(props) != 1:
            continue
        (key, mention), = props
        left, right = clause[:mention.start()].strip().casefold(), clause[mention.end():].strip().casefold()
        cue = _position_cue(left, right)
        if not cue:
            continue
        location, moving = cue
        holder = None
        if location == 'held':
            side = right if right.startswith('held by ') else left
            people = [k for k, a in assets.items() if a.kind == 'character' and re.search(
                rf'(?<![a-z0-9_]){re.escape(a.name.casefold())}(?![a-z0-9_])', side)]
            holder = people[0] if len(people) == 1 else None
        yield PropTransition(assetKey=key, location=location, holderRef=holder), moving


def static_placement(state: PropTransition) -> str:
    """Only a static result belongs in the next opening."""
    detail = (state.detail or '').strip()
    return '' if re.search(r'滚落|摘下|\b(?:rolls to|drops|falls)\b', detail, re.I) else detail


def _conflict(a: PropTransition, b: PropTransition) -> bool:
    if b.location == 'removed' and a.location in {'held', 'placed', 'ground'}:
        return False
    if a.location != b.location:
        return True
    return bool(a.holderRef and b.holderRef and a.holderRef != b.holderRef)


def _description(state: PropTransition, assets, locale: str) -> str:
    name = assets[state.assetKey].name
    holder = assets[state.holderRef].name if state.holderRef else ''
    if locale == 'en-US':
        position = {
            'held': f'held by {holder}' if holder else 'held',
            'ground': 'on the ground',
            'removed': 'moved aside',
            'installed': 'attached in place',
            'placed': 'set down',
        }[state.location]
        phrase = f'{name} remains {position}'
    else:
        position = {
            'held': f'由{holder}持有' if holder else '被持有',
            'ground': '在地上',
            'removed': '在一旁',
            'installed': '固定在原位',
            'placed': '在放置处',
        }[state.location]
        phrase = f'{name}仍{position}'
    if state.detail:
        detail = resolve_at_entity_tokens(state.detail, assets, locale=locale)
        phrase += f' ({detail})' if locale == 'en-US' else f'（{detail}）'
    return phrase


PropOpenings = dict[str, dict[str, PropTransition]]


def prop_continuity(plan: Any, *, locale: str = 'zh-CN') -> tuple[PropOpenings, list[tuple[str, str, str]]]:
    """Return prior positions by shot and object, plus contradictory shot, asset and message triples."""
    openings, conflicts, _ = _trace_positions(plan, locale)
    return openings, conflicts


def _trace_positions(plan, locale):
    from .drama_script import effective_shot_key

    assets = {a.key: a for a in plan.assets}
    if not any(a.kind == 'prop' for a in assets.values()) and not any(
        shot.propTransitions for scene in plan.scenes for shot in scene.shots
    ):
        return {}, [], set()
    openings: PropOpenings = {}
    conflicts: dict[tuple[str, str], str] = {}
    states: dict[str, PropTransition] = {}
    early_landings: set[str] = set()
    en = locale == 'en-US'
    index = 0
    for scene in plan.scenes:
        for shot in scene.shots:
            index += 1
            shot_key = effective_shot_key(shot, index)
            num = shot.number
            opening = '\n'.join(filter(None, (
                shot.clipSceneBlocking, shot.firstFrame or shot.visualPrompt, shot.blockingPosition,
            )))
            motion = shot.actionAndLanding or shot.motionPrompt or ''
            declared = {}
            for transition in shot.propTransitions:
                key = strip_at_prefix(transition.assetKey, assets)
                holder = strip_at_prefix(transition.holderRef, assets) or None
                if (
                    key not in assets or assets[key].kind != 'prop'
                    or (transition.location == 'held') != bool(holder)
                    or (holder and (holder not in assets or assets[holder].kind != 'character'))
                ):
                    conflicts[shot_key, key] = (
                        f'Shot {num} needs a registered object and a valid holder for a held item.'
                        if en else f'镜头{num}需引用已登记的物件，持有态须指向已登记的持有者。'
                    )
                    continue
                if key in declared:
                    conflicts[shot_key, key] = (
                        f'Shot {num} must specify one final position per object.'
                        if en else f'镜头{num}的每件道具只能登记一个最终落点。'
                    )
                declared[key] = transition.model_copy(update={'assetKey': key, 'holderRef': holder})

            if states:
                openings[shot_key] = states.copy()
            action = list(_evidence(shot.shotProse or motion or (shot.text if not opening else ''), assets))
            if shot.shotProse and motion and motion != shot.shotProse:
                covered = {s.assetKey for s, _ in action}
                action.extend((s, move) for s, move in _evidence(motion, assets) if s.assetKey not in covered)
            moves = {s.assetKey: s for s, move in action if move}
            claims = [s for s, _ in _evidence(opening, assets)]
            claims.extend(s for s, move in action if not move and s.assetKey not in declared)
            for claim in claims:
                key = claim.assetKey
                previous = states.get(key)
                if previous and _conflict(previous, claim):
                    expected = _description(previous, assets, locale)
                    conflicts[shot_key, key] = (
                        f'Shot {num} contradicts the preceding position without a move. Expected {expected}.'
                        if en else f'镜头{num}未交代移动或转手却改变了物件位置，应为{expected}。'
                    )
                    landing = declared.get(key) or moves.get(key)
                    if landing and not _conflict(landing, claim):
                        early_landings.add(shot_key)
            for key, observed in moves.items():
                if key in declared:
                    if _conflict(declared[key], observed):
                        expected = _description(declared[key], assets, locale)
                        conflicts[shot_key, key] = (
                            f'Shot {num} contradicts its recorded result. Expected {expected}.'
                            if en else f'镜头{num}的动作与登记的落点不符，应为{expected}。'
                        )
                elif not (shot.beatKind or shot.dominantSubjectKey or shot.propTransitions):
                    states[key] = observed
                elif key not in states or _conflict(states[key], observed):
                    conflicts[shot_key, key] = (
                        f'Shot {num} changes {assets[key].name} without recording a propTransition.'
                        if en else f'镜头{num}改变了{assets[key].name}的位置，请在 propTransitions 登记最终落点。'
                    )
            states.update(declared)
    return openings, [(shot_key, key, msg) for (shot_key, key), msg in conflicts.items()], early_landings


def scope_directed_openings(plan: Any) -> Any:
    """Reject a generated clip header that puts a recorded landing before its action."""
    _, _, early_landings = _trace_positions(plan, 'zh-CN')
    if not early_landings:
        return plan

    from .drama_script import effective_shot_key

    indices = count(1)

    def scoped(shot):
        key = effective_shot_key(shot, next(indices))
        if shot.clipSceneBlocking and shot.firstFrame and key in early_landings:
            return shot.model_copy(update={'clipSceneBlocking': None})
        return shot

    return plan.model_copy(update={'scenes': tuple(
        scene.model_copy(update={'shots': tuple(map(scoped, scene.shots))}) for scene in plan.scenes
    )})
