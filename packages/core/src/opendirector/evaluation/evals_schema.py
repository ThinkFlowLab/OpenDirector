"""Shared evals.json validation and normalization for skill evaluation suites."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any


class EvalsSchemaError(ValueError):
    """Raised when an evals suite does not follow the shared schema."""


def _error(path: str, message: str) -> EvalsSchemaError:
    return EvalsSchemaError(f'{path}: {message}')


def _string(value: Any, path: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise _error(path, 'must be a non-empty string')
    return value


def _string_list(value: Any, path: str, *, allow_empty: bool = True) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise _error(path, 'must be a list of strings')
    items = []
    for index, item in enumerate(value):
        items.append(_string(item, f'{path}[{index}]'))
    if not allow_empty and not items:
        raise _error(path, 'must not be empty')
    if len(set(items)) != len(items):
        raise _error(path, 'contains duplicate entries')
    return items


def _routing(value: Any, path: str, *, negative: bool = False) -> dict[str, list[str]]:
    if not isinstance(value, dict):
        raise _error(path, 'must be an object with expect and mustNot lists')
    unknown = set(value) - {'expect', 'mustNot'}
    if unknown:
        raise _error(path, f'unknown keys: {sorted(unknown)}')
    expect = _string_list(value.get('expect'), f'{path}.expect')
    must_not = _string_list(value.get('mustNot'), f'{path}.mustNot')
    if negative:
        if expect:
            raise _error(f'{path}.expect', 'negative prompts cannot expect a skill')
        if not must_not:
            raise _error(f'{path}.mustNot', 'negative prompts require at least one prohibited skill')
    elif not expect and not must_not:
        raise _error(path, 'routing requires expect or mustNot')
    overlap = set(expect) & set(must_not)
    if overlap:
        raise _error(path, f'skills cannot be both expected and prohibited: {sorted(overlap)}')
    return {'expect': expect, 'mustNot': must_not}


def _artifact(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _error(path, 'must be an object')
    kind = _string(value.get('kind'), f'{path}.kind')
    path_value = _string(value.get('path'), f'{path}.path') if 'path' in value else ''
    allowed = {
        'kind', 'path', 'ffprobe', 'reimport', 'textContains', 'regex',
        'name', 'optional', 'minCount',
    }
    unknown = set(value) - allowed
    if unknown:
        raise _error(path, f'unknown keys: {sorted(unknown)}')
    if kind not in {'document', 'text', 'asset', 'image', 'video', 'audio', 'timeline', 'plan',
                   'verification', 'edit', 'commands', 'prompt'}:
        raise _error(f'{path}.kind', f'unsupported artifact kind: {kind}')
    artifact: dict[str, Any] = {'kind': kind, 'path': path_value}
    if 'name' in value:
        artifact['name'] = _string(value['name'], f'{path}.name')
    if 'textContains' in value:
        artifact['textContains'] = _string_list(value['textContains'], f'{path}.textContains')
    if 'regex' in value:
        artifact['regex'] = _string(value['regex'], f'{path}.regex')
    if 'reimport' in value:
        if type(value['reimport']) is not bool:
            raise _error(f'{path}.reimport', 'must be a boolean')
        artifact['reimport'] = value['reimport']
    if 'optional' in value:
        if type(value['optional']) is not bool:
            raise _error(f'{path}.optional', 'must be a boolean')
        artifact['optional'] = value['optional']
    if 'minCount' in value:
        count = value['minCount']
        if type(count) is not int or count < 1:
            raise _error(f'{path}.minCount', 'must be a positive integer')
        artifact['minCount'] = count
    if 'ffprobe' in value:
        probe = value['ffprobe']
        if not isinstance(probe, dict) or not probe:
            raise _error(f'{path}.ffprobe', 'must be a non-empty object')
        probe_fields = {
            'width', 'height', 'codec', 'duration', 'durationMin', 'durationMax',
            'minDuration', 'maxDuration', 'frames', 'format', 'resolution',
        }
        unknown_probe = set(probe) - probe_fields
        if unknown_probe:
            raise _error(f'{path}.ffprobe', f'unknown keys: {sorted(unknown_probe)}')
        for key, item in probe.items():
            if key in {'codec', 'format', 'resolution'}:
                _string(item, f'{path}.ffprobe.{key}')
            elif type(item) not in {int, float}:
                raise _error(f'{path}.ffprobe.{key}', 'must be a number')
            else:
                try:
                    finite = math.isfinite(item)
                except OverflowError:
                    finite = False
                if not finite or item < 0:
                    raise _error(f'{path}.ffprobe.{key}', 'must be a finite non-negative number')
        artifact['ffprobe'] = dict(probe)
    return artifact


def _expect(value: Any, path: str) -> dict[str, Any]:
    if value is None:
        return {'objects': [], 'commands': [], 'artifacts': []}
    if not isinstance(value, dict):
        raise _error(path, 'must be an object')
    unknown = set(value) - {'objects', 'commands', 'artifacts', 'rubric'}
    if unknown:
        raise _error(path, f'unknown keys: {sorted(unknown)}')
    objects = []
    raw_objects = value.get('objects') if value.get('objects') is not None else []
    if not isinstance(raw_objects, list):
        raise _error(f'{path}.objects', 'must be a list')
    for index, item in enumerate(raw_objects):
        if isinstance(item, str):
            objects.append(_string(item, f'{path}.objects[{index}]'))
        elif isinstance(item, dict) and isinstance(item.get('name'), str) and item['name'].strip():
            objects.append(dict(item))
        else:
            raise _error(f'{path}.objects[{index}]', 'must be a string or an object with name')
    commands = []
    raw_commands = value.get('commands') if value.get('commands') is not None else []
    if not isinstance(raw_commands, list):
        raise _error(f'{path}.commands', 'must be a list')
    for index, item in enumerate(raw_commands):
        if isinstance(item, str):
            commands.append(_string(item, f'{path}.commands[{index}]'))
        elif isinstance(item, dict):
            command = _string(item.get('type'), f'{path}.commands[{index}].type')
            entry = {'type': command}
            if 'status' in item:
                entry['status'] = _string(item['status'], f'{path}.commands[{index}].status')
            commands.append(entry)
        else:
            raise _error(f'{path}.commands[{index}]', 'must be a string or object')
    artifacts = []
    raw_artifacts = value.get('artifacts') if value.get('artifacts') is not None else []
    if not isinstance(raw_artifacts, list):
        raise _error(f'{path}.artifacts', 'must be a list')
    for index, item in enumerate(raw_artifacts):
        artifacts.append(_artifact(item, f'{path}.artifacts[{index}]'))
    result: dict[str, Any] = {'objects': objects, 'commands': commands, 'artifacts': artifacts}
    if 'rubric' in value and value['rubric'] is not None:
        rubric = value['rubric']
        if isinstance(rubric, str):
            result['rubric'] = _string(rubric, f'{path}.rubric')
        elif isinstance(rubric, dict):
            result['rubric'] = dict(rubric)
        else:
            raise _error(f'{path}.rubric', 'must be a string or object')
    return result


def _priority(value: Any, path: str) -> str:
    if value is None:
        return 'P0'
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return 'P0' if value == 0 else f'P{value}'
    if isinstance(value, str) and value.strip().upper().startswith('P'):
        label = value.strip().upper()
        if label[1:].isdigit():
            return label
    raise _error(path, 'must be a non-negative integer or P-label such as P0')


def _repeat_override(value: Any, rationale: Any, path: str) -> int | None:
    if value is None:
        return None
    if type(value) is not int or value < 1 or value > 100:
        raise _error(f'{path}.repeats', 'must be an integer between 1 and 100')
    if not isinstance(rationale, str) or not rationale.strip():
        raise _error(f'{path}.repeatsRationale', 'repeat overrides require a rationale')
    return value


def validate_evals(data: Any, *, skill_name: str | None = None) -> dict[str, Any]:
    """Validate and normalize one evals suite while preserving schema keys."""
    if not isinstance(data, dict):
        raise _error('$', 'must be a JSON object')
    allowed = {
        'skill', 'version', 'cases', 'negatives', 'category', 'description',
        'repeats', 'repeatsRationale',
    }
    unknown = set(data) - allowed
    if unknown:
        raise _error('$', f'unknown keys: {sorted(unknown)}')
    skill = _string(data.get('skill'), '$.skill')
    if skill_name is not None and skill != skill_name:
        raise _error('$.skill', f'must match directory skill name {skill_name!r}')
    version = _string(data.get('version'), '$.version')
    cases_raw = data.get('cases')
    if not isinstance(cases_raw, list) or not cases_raw:
        raise _error('$.cases', 'must be a non-empty list')
    cases = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(cases_raw):
        path = f'$.cases[{index}]'
        if not isinstance(raw, dict):
            raise _error(path, 'must be an object')
        case_allowed = {
            'id', 'prompt', 'fixtures', 'routing', 'expect', 'priority',
            'repeats', 'repeatsRationale', 'tags',
        }
        unknown_case = set(raw) - case_allowed
        if unknown_case:
            raise _error(path, f'unknown keys: {sorted(unknown_case)}')
        case_id = _string(raw.get('id'), f'{path}.id')
        if case_id in seen_ids:
            raise _error(f'{path}.id', f'duplicate case id: {case_id}')
        seen_ids.add(case_id)
        case = {
            'id': case_id,
            'prompt': _string(raw.get('prompt'), f'{path}.prompt'),
            'fixtures': _string_list(raw.get('fixtures'), f'{path}.fixtures'),
            'routing': _routing(raw.get('routing'), f'{path}.routing'),
            'expect': _expect(raw.get('expect'), f'{path}.expect'),
            'priority': _priority(raw.get('priority'), f'{path}.priority'),
        }
        repeats = _repeat_override(raw.get('repeats'), raw.get('repeatsRationale'), path)
        if repeats is not None:
            case['repeats'] = repeats
            case['repeatsRationale'] = raw['repeatsRationale']
        if 'tags' in raw:
            case['tags'] = _string_list(raw['tags'], f'{path}.tags')
        cases.append(case)
    negatives_raw = data.get('negatives') if data.get('negatives') is not None else []
    if not isinstance(negatives_raw, list):
        raise _error('$.negatives', 'must be a list')
    negatives = []
    for index, raw in enumerate(negatives_raw):
        path = f'$.negatives[{index}]'
        if not isinstance(raw, dict):
            raise _error(path, 'must be an object')
        negative_allowed = {'id', 'prompt', 'routing'}
        unknown_negative = set(raw) - negative_allowed
        if unknown_negative:
            raise _error(path, f'unknown keys: {sorted(unknown_negative)}')
        negative_id = raw.get('id') or f'negative-{index + 1}'
        negative_id = _string(negative_id, f'{path}.id')
        if negative_id in seen_ids:
            raise _error(f'{path}.id', f'duplicate case id: {negative_id}')
        seen_ids.add(negative_id)
        negatives.append({
            'id': negative_id,
            'prompt': _string(raw.get('prompt'), f'{path}.prompt'),
            'routing': _routing(raw.get('routing'), f'{path}.routing', negative=True),
        })
    result: dict[str, Any] = {
        'skill': skill,
        'version': version,
        'cases': cases,
        'negatives': negatives,
    }
    if 'category' in data:
        result['category'] = _string(data['category'], '$.category')
    if 'description' in data:
        result['description'] = _string(data['description'], '$.description')
    top_repeats = _repeat_override(data.get('repeats'), data.get('repeatsRationale'), '$')
    if top_repeats is not None:
        result['repeats'] = top_repeats
        result['repeatsRationale'] = data['repeatsRationale']
    return result


def load_evals(path: Path | str, *, skill_name: str | None = None) -> dict[str, Any]:
    source = Path(path)
    try:
        data = json.loads(source.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as failure:
        raise EvalsSchemaError(f'{source}: unable to read evals JSON: {failure}') from None
    return validate_evals(data, skill_name=skill_name)


def is_creative(suite: dict[str, Any], case: dict[str, Any]) -> bool:
    if case.get('tags') and 'creative' in case['tags']:
        return True
    if suite.get('category') == 'creative':
        return True
    return suite['skill'].startswith(('video-', 'short-', 'ecommerce-'))
