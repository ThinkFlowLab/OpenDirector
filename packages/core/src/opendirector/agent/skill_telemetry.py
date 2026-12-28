import hashlib
import json
import re
import shlex
from pathlib import Path

from opendirector.domain.creation.library_skills import is_script_path
from opendirector.domain.creation.skill_contract import (
    SkillContractInvalidError,
    SkillContractTooLargeError,
    parse_contract_schema,
)

NATIVE_TELEMETRY_RUNTIMES = frozenset({'opencode', 'codex', 'claude', 'workbuddy', 'pi', 'deepseek'})
_READ_IDENTITY_KEYS = ('skillId', 'version', 'documentFingerprint', 'contractDigest', 'scriptTrust')
_SKILL_TOOLS = frozenset({'skill', 'skills', 'load_skill', 'use_skill', 'invoke_skill'})
_READ_TOOLS = frozenset({
    'read', 'read_file', 'readfile', 'view', 'view_file', 'open', 'open_file', 'cat',
})
_SHELL_READ_TOOLS = frozenset({'command_execution', 'shell', 'exec_command'})
_TERMINAL_SUCCESS = frozenset({'completed', 'success'})
_TOKEN_BREAK = re.compile(r'[\s"\'`<>|,;:()\[\]{}]+')
_SKILL_PATH = re.compile(
    r'(?<![A-Za-z0-9._-])(?:\.agents|plugin)/skills/'
    r'(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)'
    r'(?:/(?P<path>[^\s"\'`<>|,;:()\[\]{}]+))?'
)


def _text(value):
    return value if isinstance(value, str) else ''


def _pending_map(state):
    if not isinstance(state, dict):
        return None
    pending = state.get('pending')
    if not isinstance(pending, dict):
        pending = {}
        state['pending'] = pending
    return pending


def _contract_dependencies(entry):
    contract_data = None
    for resource in entry.get('resources') or ():
        if isinstance(resource, dict) and resource.get('path') == 'skill.json':
            data = resource.get('data')
            if isinstance(data, str):
                data = data.encode('utf-8')
            if isinstance(data, (bytes, bytearray)):
                contract_data = bytes(data)
            break
    if contract_data is not None:
        try:
            contract = parse_contract_schema(contract_data, str(entry.get('name') or ''))
        except (SkillContractInvalidError, SkillContractTooLargeError, TypeError, ValueError):
            return ()
        return tuple(contract.dependencies)
    raw = entry.get('contract')
    if isinstance(raw, dict) and isinstance(raw.get('dependencies'), (list, tuple)):
        return tuple(item for item in raw['dependencies'] if isinstance(item, str) and item)
    raw = entry.get('dependencies')
    if isinstance(raw, (list, tuple)):
        return tuple(item for item in raw if isinstance(item, str) and item)
    return ()


def dependency_downgrades(selected_names, entries, materialized_names=None):
    lookup = {
        item['name']: item for item in entries or ()
        if isinstance(item, dict) and isinstance(item.get('name'), str) and item['name']
    }
    materialized = set(materialized_names) if materialized_names is not None else set(lookup)
    recorded = []
    seen = set()

    def visit(owner, name, chain):
        for dependency in _contract_dependencies(lookup[name]):
            if dependency == name or dependency in chain:
                continue
            if dependency not in lookup:
                row = {'skill': owner, 'stage': dependency, 'reason': 'dependency_unavailable'}
            elif dependency not in materialized:
                row = {'skill': owner, 'stage': dependency, 'reason': 'stage_not_materialized'}
            else:
                visit(owner, dependency, chain | {dependency})
                continue
            key = (row['skill'], row['stage'], row['reason'])
            if key not in seen:
                seen.add(key)
                recorded.append(row)

    for selected in selected_names or ():
        if isinstance(selected, str) and selected in lookup:
            visit(selected, selected, {selected})
    return recorded


def _read_record(entry, kind, path, data):
    record = {'kind': kind, 'name': entry['name']}
    if path and kind != 'manifest':
        record['path'] = path
    for key in _READ_IDENTITY_KEYS:
        value = entry.get(key)
        if value is not None:
            record[key] = value
    record['digest'] = 'sha256:' + hashlib.sha256(bytes(data)).hexdigest()
    return record


def _json_text(value, depth=0):
    if depth > 6 or value is None or isinstance(value, (bool, int, float)):
        return []
    if isinstance(value, str):
        if len(value) > 200_000:
            value = value[:200_000]
        stripped = value.strip()
        if stripped[:1] in {'{', '['}:
            try:
                return _json_text(json.loads(stripped), depth + 1)
            except (ValueError, TypeError, RecursionError):
                pass
        return [value]
    if isinstance(value, (bytes, bytearray)):
        return []
    if isinstance(value, dict):
        output = []
        for item in list(value.values())[:200]:
            output.extend(_json_text(item, depth + 1))
        return output
    if isinstance(value, (list, tuple)):
        output = []
        for item in list(value)[:200]:
            output.extend(_json_text(item, depth + 1))
        return output
    return []


def _tool_payloads(runtime, raw, state=None):
    if not isinstance(raw, dict):
        return []
    kind = _text(raw.get('type'))
    if runtime == 'opencode':
        if kind != 'tool_use':
            return []
        part = raw.get('part') if isinstance(raw.get('part'), dict) else {}
        part_state = part.get('state') if isinstance(part.get('state'), dict) else {}
        status = _text(part_state.get('status'))
        if (status not in _TERMINAL_SUCCESS
                or part_state.get('error') or part.get('isError')):
            return []
        tool = part.get('tool') or part.get('name')
        arguments = part_state.get('input', part.get('input'))
        return [(tool, arguments)]
    if runtime in {'claude', 'workbuddy'}:
        message = raw.get('message') if isinstance(raw.get('message'), dict) else {}
        content = message.get('content')
        if not isinstance(content, (list, tuple)):
            return []
        pending = _pending_map(state)
        if kind == 'user':
            payloads = []
            for part in content:
                if not isinstance(part, dict) or _text(part.get('type')) != 'tool_result':
                    continue
                call_id = part.get('tool_use_id')
                if not isinstance(call_id, str) or not call_id:
                    continue
                queued = pending.pop(call_id, None) if pending is not None else None
                if queued is not None and not (part.get('is_error') or part.get('error')):
                    payloads.append(queued)
            return payloads
        if kind != 'assistant' or pending is None:
            return []
        payloads = []
        for part in content:
            if not (isinstance(part, dict) and _text(part.get('type')) == 'tool_use'
                    and not part.get('is_error') and not part.get('error')):
                continue
            call_id = part.get('id')
            if not isinstance(call_id, str) or not call_id:
                continue
            pending[call_id] = (part.get('name'), part.get('input'))
        return payloads
    if runtime == 'codex':
        if kind != 'item.completed':
            return []
        item = raw.get('item')
        if not isinstance(item, dict):
            return []
        item_type = _text(item.get('type'))
        if item_type in {'agent_message', 'reasoning', 'error'}:
            return []
        status = _text(item.get('status'))
        if status in {'failed', 'error'} or item.get('error') or item.get('exit_code') not in (None, 0):
            return []
        arguments = {key: item[key] for key in ('arguments', 'input', 'command', 'cmd', 'path', 'query', 'prompt')
                     if key in item}
        if not arguments:
            return []
        return [(item.get('tool') or item.get('name') or item.get('type'), arguments)]
    if runtime == 'pi':
        pending = _pending_map(state)
        if kind in {'tool_execution_start', 'tool_execution_update', 'tool_execution_end'}:
            call_id = raw.get('toolCallId')
            if not isinstance(call_id, str) or not call_id:
                return []
            result = raw.get('result') if isinstance(raw.get('result'), dict) else {}
            failed = (raw.get('isError') or raw.get('error') or result.get('isError')
                      or result.get('error'))
            tool = raw.get('toolName') or raw.get('tool') or raw.get('name')
            arguments = raw.get('args', raw.get('arguments', raw.get('input')))
            payload = (tool, arguments)
            if failed:
                if pending is not None:
                    pending.pop(('pi', call_id), None)
                return []
            if kind != 'tool_execution_end':
                if pending is not None:
                    queued = pending.get(('pi', call_id))
                    if queued is not None and arguments is None:
                        tool = tool or queued[0]
                        arguments = queued[1]
                    if tool is not None or arguments is not None:
                        pending[('pi', call_id)] = (tool, arguments)
                return []
            queued = pending.pop(('pi', call_id), None) if pending is not None else None
            if arguments is None and queued is not None:
                tool, arguments = queued
                payload = (tool, arguments)
            elif queued is not None and tool is None:
                payload = (queued[0], arguments)
            return [payload]
        if kind == 'message_end':
            message = raw.get('message') if isinstance(raw.get('message'), dict) else {}
            content = message.get('content')
            if not isinstance(content, (list, tuple)):
                return []
            queued_payloads = []
            for part in content:
                if not (isinstance(part, dict) and _text(part.get('type')) in {'toolCall', 'tool_use'}
                        and not part.get('isError') and not part.get('error')):
                    continue
                call_id = part.get('id') or part.get('toolCallId')
                if not isinstance(call_id, str) or not call_id:
                    continue
                tool = part.get('name') or part.get('toolName')
                arguments = part.get('arguments', part.get('args', part.get('input')))
                if pending is not None:
                    pending[('pi', call_id)] = (tool, arguments)
            return queued_payloads
        return []
    if runtime == 'deepseek':
        if raw.get('method') != 'session/update':
            return []
        params = raw.get('params') if isinstance(raw.get('params'), dict) else {}
        update = params.get('update') if isinstance(params.get('update'), dict) else {}
        if _text(update.get('sessionUpdate')) not in {'tool_call', 'tool_call_update'}:
            return []
        pending = _pending_map(state)
        call_id = update.get('toolCallId')
        if not isinstance(call_id, str) or not call_id:
            return []
        status = _text(update.get('status'))
        if status in {'failed', 'error'} or update.get('isError') or update.get('error'):
            if pending is not None:
                pending.pop(('deepseek', call_id), None)
            return []
        pending_key = ('deepseek', call_id)
        queued = pending.get(pending_key) if pending is not None else None
        has_request = 'rawInput' in update
        title = update.get('title')
        if has_request:
            payload = (title or (queued[0] if queued is not None else call_id), update.get('rawInput'))
        else:
            payload = queued if queued is not None else (title or call_id, update.get('content'))
        if status not in _TERMINAL_SUCCESS:
            if has_request and pending is not None:
                pending[pending_key] = payload
            return []
        if pending is not None:
            pending.pop(pending_key, None)
        return [payload]
    return []


def _normalized_tool(tool):
    if not isinstance(tool, str):
        return ''
    return re.sub(r'[^a-z0-9]+', '_', tool.casefold()).strip('_')


def _command_text(arguments):
    if isinstance(arguments, str):
        try:
            parsed = json.loads(arguments)
        except (ValueError, TypeError, RecursionError):
            parsed = None
        if isinstance(parsed, dict):
            arguments = parsed
    if not isinstance(arguments, dict):
        return ''
    for key in ('command', 'cmd', 'arguments', 'input'):
        value = arguments.get(key)
        if isinstance(value, str):
            return value
        if isinstance(value, list) and value and all(isinstance(item, str) for item in value):
            return ' '.join(value)
    return ''


def _shell_tokens(command):
    try:
        tokens = shlex.split(command, posix=False)
    except (ValueError, TypeError):
        return []
    return [
        token[1:-1] if len(token) >= 2 and token[0] == token[-1] and token[0] in {'"', "'"}
        else token
        for token in tokens
    ]


def _codex_read_targets(arguments, depth=0):
    command = _command_text(arguments).strip()
    if not command or depth > 2 or any(ch in command for ch in '\r\n|&;<>'):
        return []
    tokens = _shell_tokens(command)
    if not tokens:
        return []
    name = tokens[0].replace('\\', '/').rsplit('/', 1)[-1].casefold()
    if name in {'sh', 'bash', 'zsh', 'dash'}:
        for index, token in enumerate(tokens[1:], 1):
            if token in {'-c', '-lc', '-ec', '-cl'}:
                return _codex_read_targets({'command': ' '.join(tokens[index + 1:])}, depth + 1)
        return []
    if name in {'cmd', 'cmd.exe'}:
        if len(tokens) >= 3 and tokens[1].casefold() in {'/c', '/k'}:
            return _codex_read_targets({'command': ' '.join(tokens[2:])}, depth + 1)
        return []
    if name in {'powershell', 'powershell.exe', 'pwsh', 'pwsh.exe'}:
        for index, token in enumerate(tokens[1:], 1):
            if token.casefold() in {'-command', '-c'}:
                return _codex_read_targets({'command': ' '.join(tokens[index + 1:])}, depth + 1)
        return []
    if name in {'get-content', 'gc'}:
        targets = []
        expect_path = False
        for token in tokens[1:]:
            if expect_path:
                targets.append(token)
                expect_path = False
            elif token.casefold() in {'-path', '-literalpath'}:
                expect_path = True
            elif not token.startswith('-'):
                targets.append(token)
        return targets
    if name not in {'cat', 'type'}:
        return []
    return [token for token in tokens[1:] if token and not token.startswith('-')]


def _read_texts(runtime, tool, arguments):
    normalized = _normalized_tool(tool)
    if runtime == 'codex' and normalized in _SHELL_READ_TOOLS:
        return _codex_read_targets(arguments)
    if normalized in _READ_TOOLS:
        return _json_text(arguments)
    return []


def _skill_tool_candidates(tool, arguments):
    if _normalized_tool(tool) not in _SKILL_TOOLS:
        return []
    parsed = []
    if isinstance(arguments, str):
        try:
            value = json.loads(arguments)
        except (ValueError, TypeError, RecursionError):
            value = None
        if isinstance(value, dict):
            arguments = value
    if isinstance(arguments, dict):
        for key in ('name', 'skill', 'skillName', 'skill_name'):
            value = arguments.get(key)
            if isinstance(value, str) and value.strip():
                parsed.append(value)
    return parsed


def _skill_candidate(value):
    if not isinstance(value, str):
        return None
    candidate = value.strip().lstrip('/')
    if candidate.startswith('opendirector:'):
        candidate = candidate.split(':', 1)[1]
    elif candidate.startswith('opendirector/'):
        candidate = candidate.split('/', 1)[1]
    return candidate if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', candidate) else None


def _materialized_root(entry):
    root = entry.get('_materializedRoot')
    if not isinstance(root, str) or not root:
        return None
    try:
        resolved = Path(root).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None
    return resolved if resolved.is_dir() else None


def _materialized_files(entry):
    files = entry.get('_materializedFiles')
    if not isinstance(files, (list, tuple, set)):
        return set()
    return {item for item in files if isinstance(item, str)}


def _declared_file(entry, relative):
    if relative not in _materialized_files(entry):
        return False
    if relative.casefold() == 'skill.md':
        return True
    for resource in entry.get('resources') or ():
        if not isinstance(resource, dict) or resource.get('path') != relative:
            continue
        data = resource.get('data')
        if isinstance(data, (str, bytes, bytearray)):
            return True
    return False


def _target_candidate(entry, token):
    root = _materialized_root(entry)
    if root is None:
        return None
    text = token.replace('\\', '/')
    path = Path(text)
    if not path.is_absolute():
        if len(root.parents) < 3:
            return None
        work = root.parents[2]
        if text.startswith('plugin/skills/'):
            path = work / '.agents/skills' / text[len('plugin/skills/'):]
        else:
            path = work / text
    try:
        target = path.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None
    if root not in target.parents or not target.is_file():
        return None
    return root, target


def _matched_token(normalized, match):
    left = _TOKEN_BREAK.split(normalized[:match.start()])[-1]
    right = _TOKEN_BREAK.split(normalized[match.end():])[0]
    return left + match.group(0) + right


def _manifest_bytes(entry):
    if 'SKILL.md' not in _materialized_files(entry):
        return None
    root = _materialized_root(entry)
    if root is None:
        return None
    try:
        target = (root / 'SKILL.md').resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None
    if root not in target.parents or not target.is_file():
        return None
    try:
        return target.read_bytes()
    except OSError:
        return None


def native_skill_reads(runtime, raw, entries, state=None):
    if runtime not in NATIVE_TELEMETRY_RUNTIMES:
        return []
    lookup = {
        item['name']: item for item in entries or ()
        if isinstance(item, dict) and isinstance(item.get('name'), str) and item['name']
    }
    records = []
    seen = set()

    def append(record):
        key = (record.get('kind'), record.get('name'), record.get('path'))
        if key not in seen:
            seen.add(key)
            records.append(record)

    for tool, arguments in _tool_payloads(runtime, raw, state):
        for text in _read_texts(runtime, tool, arguments):
            normalized = text.replace('\\', '/')
            for match in _SKILL_PATH.finditer(normalized):
                name = match.group('name')
                entry = lookup.get(name)
                if entry is None:
                    continue
                relative = (match.group('path') or '').strip('/')
                if relative:
                    parts = relative.split('/')
                    if any(part in {'', '.', '..'} or ':' in part for part in parts):
                        continue
                    if any(ord(ch) < 32 or ord(ch) == 127 for ch in relative):
                        continue
                if not relative or relative.casefold() == 'skill.md':
                    relative = 'SKILL.md'
                if not _declared_file(entry, relative):
                    continue
                resolved = _target_candidate(entry, _matched_token(normalized, match))
                if resolved is None:
                    continue
                root, target = resolved
                try:
                    if target.relative_to(root).as_posix() != relative:
                        continue
                    data = target.read_bytes()
                except (OSError, ValueError):
                    continue
                kind = 'script' if is_script_path(relative) else (
                    'manifest' if relative.casefold() == 'skill.md' else 'resource')
                append(_read_record(
                    entry, kind, None if kind == 'manifest' else relative, data))
        for candidate in _skill_tool_candidates(tool, arguments):
            name = _skill_candidate(candidate)
            if name in lookup:
                data = _manifest_bytes(lookup[name])
                if data is not None:
                    append(_read_record(lookup[name], 'manifest', None, data))
    return records
