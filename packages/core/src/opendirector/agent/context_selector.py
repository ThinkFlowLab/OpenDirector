"""Budgeted context selection, execution summaries and frozen reference rendering."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any
from uuid import UUID, uuid5

from pydantic import ValidationError

from opendirector.agent import compaction as compaction_runtime
from opendirector.agent.context import context_digest
from opendirector.agent.budget import (
    ContextBudgetError,
    budget_error_message,
    context_budget_bytes,
    estimate_context,
    omitted_note,
)
from opendirector.agent.compaction import SUMMARY_SECTIONS, CompactionConfig
from opendirector.agent.references import TurnReference
from opendirector.agent.tools import runtime_instructions

DEFAULT_RECENT_TURNS = 4
LAYER_ORDER = ('system', 'current', 'state', 'recent', 'summary', 'references')
_LEGACY_VETO_MARKERS = (
    '必须', '不要', '记住', '偏好', '保持', 'prefer', 'must', 'never',
    'always', 'remember', 'keep ', 'use ',
)
_VETO_MARKERS = (
    '必须', '不要', '不得', '禁止', '禁用', '否决', '拒绝', '取消', '记住', '偏好',
    '保持', 'prefer', 'must', 'never', 'always', 'remember', 'keep ', 'use ',
    'veto', 'do not', "don't", 'must not', 'not allowed',
)
_REFERENCE_INSTRUCTION = (
    '\nThese are asset references, not visual observations. '
    'Inspect media with available tools before describing its contents.'
)
_PREFERENCE_INSTRUCTION = (
    '\nUse these models for new generation unless the user explicitly requests another. '
    'If unavailable or unsuitable, explain and ask before substituting. '
    'Keep existing nodes on their configured models unless the user requests a change.'
)
_STATUS_ANNOTATED = {'stopped', 'interrupted'}
_TOOL_OBJECT_KEYS = (
    'jobId', 'assetId', 'taskId', 'itemId', 'specId', 'editorId', 'objectId',
    'commandId', 'projectId', 'queryId',
)


@dataclass(frozen=True)
class Selection:
    messages: list[dict]
    stats: dict
    summary: dict | None
    summary_ref: dict | None
    summary_changed: bool
    rebuild: bool
    context_fingerprint: str
    compaction_events: tuple[dict, ...] = ()
    summary_message: str | None = None
    state_message: str | None = None
    mandatory_ledger: str | None = None


def _first_line(value: Any, limit: int = 160) -> str:
    if not isinstance(value, str):
        value = '' if value is None else str(value)
    line = ' '.join(value.split())
    return line if len(line) <= limit else line[:limit - 1] + '…'


def _collapsed(value: Any, limit: int = 160) -> str:
    if value is None:
        return '-'
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            text = str(value)
    text = ' '.join(text.split())
    if not text:
        return '-'
    return text if len(text) <= limit else text[:limit - 1] + '…'



def _safe_line(value: Any) -> str:
    return compaction_runtime.redact_credentials(value)


def _unique_all(*groups: list[str]) -> list[str]:
    merged: list[str] = []
    for values in groups:
        for value in values:
            if value and value not in merged:
                merged.append(value)
    return merged


def _message_checkpoints(message: dict) -> list[dict]:
    raw_values: list[Any] = []
    for key in ('providerCheckpoint', 'providerCheckpoints'):
        value = message.get(key)
        if isinstance(value, dict):
            raw_values.append(value)
        elif isinstance(value, list):
            raw_values.extend(value)
    result: list[dict] = []
    for raw in raw_values:
        checkpoint = compaction_runtime.normalize_checkpoint(raw)
        if checkpoint is not None and checkpoint not in result:
            result.append(checkpoint)
    return result


def _related_object_id(tool: dict) -> str | None:
    for container in (tool, tool.get('arguments'), tool.get('result')):
        if not isinstance(container, dict):
            continue
        for key in _TOOL_OBJECT_KEYS:
            value = container.get(key)
            if isinstance(value, (str, int)) and str(value):
                return str(value)
    result = tool.get('result')
    if isinstance(result, str):
        try:
            parsed = json.loads(result)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            for key in _TOOL_OBJECT_KEYS:
                value = parsed.get(key)
                if isinstance(value, (str, int)) and str(value):
                    return str(value)
    return None


def _tool_receipt(tool: dict) -> dict:
    allowed = (
        'id', 'name', 'status', 'arguments', 'result', 'resultTruncated', 'error',
        'code', 'errorCode', 'message', 'taskId', 'waitOutcome', 'jobId', 'assetId',
        'objectId', 'itemId', 'specId',
    )
    return {key: tool[key] for key in allowed if key in tool}


def _tool_summary_line(tool: dict) -> str:
    name = tool.get('name') or tool.get('id') or 'tool'
    status = tool.get('status') or 'unknown'
    code = tool.get('errorCode') or tool.get('code') or '-'
    object_id = _related_object_id(tool) or '-'
    result = tool.get('result')
    if result is None or result == '':
        result = tool.get('error') or tool.get('message') or tool.get('waitOutcome')
    return (f'- {name}: status={status}; code={code}; objectId={object_id}; '
            f'result={_collapsed(result)}')


def _group_turns(messages: list[dict]) -> list[list[dict]]:
    turns: list[list[dict]] = []
    for message in messages:
        if message.get('role') == 'user' or not turns:
            turns.append([message])
        else:
            turns[-1].append(message)
    return turns


def _turn_user(turn: list[dict]) -> dict | None:
    return next((message for message in turn if message.get('role') == 'user'), None)


def _turn_user_id(turn: list[dict]) -> str | None:
    user = _turn_user(turn)
    return str(user.get('id')) if user and user.get('id') is not None else None


def _asset_problem(asset_id: Any, fingerprint: Any, revision: Any, kind: Any,
                   assets: dict[str, Any]) -> tuple[Any, str | None]:
    if asset_id is None:
        return None, 'asset_missing'
    asset = assets.get(str(asset_id))
    if asset is None:
        return asset, 'asset_missing'
    if fingerprint is not None and str(fingerprint) != asset.fingerprint:
        return asset, 'fingerprint_mismatch'
    if revision is not None:
        try:
            if int(revision) > int(asset.revision):
                return asset, 'revision_unavailable'
        except (TypeError, ValueError):
            return asset, 'revision_invalid'
    if kind is not None and kind != asset.kind:
        return asset, 'kind_mismatch'
    return asset, None


def _attachment_frozen(attachment: dict) -> tuple[dict, Any, Any, Any, Any]:
    frozen = attachment.get('assetRef')
    if isinstance(frozen, dict):
        return ({
            **frozen,
        }, frozen.get('assetId') or frozen.get('id') or attachment.get('id'),
            frozen.get('fingerprint', attachment.get('fingerprint')),
            frozen.get('revision', attachment.get('revision')),
            frozen.get('kind', attachment.get('kind')))
    asset_id = attachment.get('id') or attachment.get('assetId')
    fingerprint = attachment.get('fingerprint')
    revision = attachment.get('revision')
    kind = attachment.get('kind')
    frozen = {'assetId': str(asset_id) if asset_id is not None else None,
              'fingerprint': fingerprint, 'revision': revision, 'kind': kind}
    return frozen, asset_id, fingerprint, revision, kind


def _tombstone_reference(raw: Any, reason: str, frozen: Any) -> dict:
    entry = ({key: value for key, value in raw.items() if key != 'pinned'}
             if isinstance(raw, dict) else {'raw': raw})
    entry['status'] = 'tombstone'
    entry['tombstone'] = {'reason': reason, 'assetRef': frozen}
    entry['pinned'] = {'binding': 'tombstone', 'status': 'tombstone', 'reason': reason}
    return entry


def _attachment_tombstone(attachment: dict, frozen: dict, asset_id: Any,
                          revision: Any, kind: Any, reason: str) -> dict:
    return {
        'id': str(asset_id) if asset_id is not None else None,
        'name': attachment.get('name'),
        'kind': kind or attachment.get('kind') or 'unknown',
        'status': 'tombstone',
        'tombstone': {'reason': reason, 'assetRef': {
            'assetId': str(asset_id) if asset_id is not None else None,
            'revision': revision,
            'fingerprint': frozen.get('fingerprint'),
            'kind': kind or attachment.get('kind'),
        }},
        'assetRef': frozen,
    }


def _render_references(message: dict, assets: dict[str, Any], directory: Path | None) -> tuple[str, list[str]]:
    additions = []
    tombstones = []
    bound = []
    for raw in message.get('turnReferences') or []:
        frozen = raw.get('asset') if isinstance(raw, dict) else None
        try:
            reference = TurnReference.model_validate(raw)
        except (ValidationError, TypeError, ValueError):
            entry = _tombstone_reference(raw, 'reference_invalid', frozen)
            bound.append(entry)
            tombstones.append(entry)
            continue
        _, problem = _asset_problem(reference.asset.assetId, reference.asset.fingerprint,
                                    reference.asset.revision, reference.asset.kind, assets)
        if problem is not None:
            entry = _tombstone_reference(reference.model_dump(mode='json', exclude_none=True),
                                         problem, reference.asset.model_dump(mode='json'))
            bound.append(entry)
            tombstones.append(entry)
            continue
        bound.append(reference.observation())
    if bound:
        additions.append('\nProject references in chat order: ' + json.dumps(bound, ensure_ascii=False))
    references = []
    for attachment in message.get('assets') or []:
        if not isinstance(attachment, dict):
            continue
        frozen, asset_id, fingerprint, revision, kind = _attachment_frozen(attachment)
        asset, problem = _asset_problem(asset_id, fingerprint, revision, kind, assets)
        if problem is not None:
            entry = _attachment_tombstone(attachment, frozen, asset_id, revision, kind, problem)
            references.append(entry)
            tombstones.append(entry)
            continue
        references.append({
            'id': str(asset.id),
            'name': attachment.get('name') or asset.name,
            'kind': asset.kind,
            'path': str((directory / asset.path).resolve()) if directory is not None else asset.path,
            'metadata': asset.metadata.model_dump(mode='json', exclude_none=True),
        })
    if references:
        additions.append('\nReferenced project assets: ' + json.dumps(references, ensure_ascii=False))
        additions.append(_REFERENCE_INSTRUCTION)
    return ''.join(additions), tombstones


def _reference_entries(message: dict, assets: dict[str, Any], directory: Path | None) -> list[dict]:
    entries: list[dict] = []
    for raw in message.get('turnReferences') or []:
        frozen = raw.get('asset') if isinstance(raw, dict) else None
        frozen = frozen if isinstance(frozen, dict) else {}
        try:
            reference = TurnReference.model_validate(raw)
        except (ValidationError, TypeError, ValueError):
            asset_id = frozen.get('assetId') or (raw.get('id') if isinstance(raw, dict) else None)
            entries.append({
                'type': 'turn_reference',
                'assetId': str(asset_id) if asset_id is not None else None,
                'referenceId': str(raw.get('id')) if isinstance(raw, dict) and raw.get('id') is not None else None,
                'name': raw.get('name') if isinstance(raw, dict) else None,
                'kind': frozen.get('kind'),
                'revision': frozen.get('revision'),
                'fingerprint': frozen.get('fingerprint'),
                'status': 'tombstone',
                'reason': 'reference_invalid',
            })
            continue
        asset, problem = _asset_problem(reference.asset.assetId, reference.asset.fingerprint,
                                        reference.asset.revision, reference.asset.kind, assets)
        entry = {
            'type': 'turn_reference',
            'assetId': str(reference.asset.assetId),
            'referenceId': str(reference.id),
            'name': reference.name,
            'kind': reference.asset.kind,
            'revision': reference.asset.revision,
            'fingerprint': reference.asset.fingerprint,
        }
        if problem is not None:
            entry['status'] = 'tombstone'
            entry['reason'] = problem
        else:
            entry['status'] = 'live'
            entry['path'] = (str((directory / asset.path).resolve())
                             if directory is not None and asset is not None else (asset.path if asset else None))
        entries.append(entry)
    for attachment in message.get('assets') or []:
        if not isinstance(attachment, dict):
            continue
        frozen, asset_id, fingerprint, revision, kind = _attachment_frozen(attachment)
        asset, problem = _asset_problem(asset_id, fingerprint, revision, kind, assets)
        entry = {
            'type': 'attachment',
            'assetId': str(asset_id) if asset_id is not None else None,
            'name': attachment.get('name') or (asset.name if asset is not None else None),
            'kind': kind or attachment.get('kind') or 'unknown',
            'revision': revision,
            'fingerprint': fingerprint,
        }
        if problem is not None:
            entry['status'] = 'tombstone'
            entry['reason'] = problem
        else:
            entry['status'] = 'live'
            entry['path'] = (str((directory / asset.path).resolve())
                             if directory is not None and asset is not None else (asset.path if asset else None))
        entries.append(entry)
    return entries


def _message_text(message: dict) -> str:
    text = message.get('text')
    if not isinstance(text, str):
        text = '' if text is None else str(text)
    status = message.get('status')
    role = message.get('role')
    if status in _STATUS_ANNOTATED:
        base = text if text.strip() else '[interrupted]'
        return base + f'\n[status: {status}]'
    if not text.strip() and role == 'assistant':
        return '[empty reply]'
    return text


def _render_message(message: dict, *, full_tools: bool, assets: dict[str, Any],
                    directory: Path | None,
                    decisions_by_message: dict[str, dict] | None = None) -> dict:
    content = _message_text(message)
    tools = [tool for tool in message.get('tools') or [] if isinstance(tool, dict)]
    if message.get('role') == 'assistant' and tools:
        if full_tools:
            content += '\nTool receipts: ' + json.dumps(
                [_tool_receipt(tool) for tool in tools], ensure_ascii=False)
        else:
            content += '\nExecution summary:\n' + '\n'.join(_tool_summary_line(tool) for tool in tools)
    decision = None
    if message.get('role') == 'assistant' and decisions_by_message:
        decision = decisions_by_message.get(str(message.get('id')))
        if decision is not None:
            content += ('\nAsked user decision (' + decision['requestId'] + '): '
                        + json.dumps(decision.get('questions', []), ensure_ascii=False))
    references, tombstones = _render_references(message, assets, directory)
    content = _safe_line(content + references)
    references = _safe_line(references)
    return {
        'message': {'role': message.get('role'), 'content': content},
        'references': references,
        'tombstones': tombstones,
        'hasTools': bool(tools),
        'decision': decision,
    }


def _render_turn(turn: list[dict], *, full_tools: bool, assets: dict[str, Any],
                 directory: Path | None,
                 decisions_by_message: dict[str, dict] | None = None) -> list[dict]:
    records: list[dict] = []
    for message in turn:
        record = _render_message(message, full_tools=full_tools, assets=assets,
                                 directory=directory,
                                 decisions_by_message=decisions_by_message)
        decision = record.pop('decision', None)
        records.append(record)
        if decision is not None and decision.get('status') == 'completed':
            records.append({
                'message': {
                    'role': 'user',
                    'content': _safe_line(
                        'Previous answers to decision (' + decision['requestId'] + '): '
                        + json.dumps(decision.get('answers', {}), ensure_ascii=False)),
                },
                'references': '',
                'tombstones': [],
                'hasTools': False,
            })
    return records


def _segment_and_reference_content(history: list[dict], current_segment: dict | None,
                                   reference_message: dict | None, assets: dict[str, Any],
                                   directory: Path | None,
                                   current_is_last: bool) -> tuple[str, str, list[dict]]:
    if current_segment is None and (not reference_message or current_is_last):
        return '', '', []
    task = current_segment['task'] if current_segment else None
    original_request = refinement_request = None
    if current_segment is not None:
        for message in history:
            if message.get('role') != 'user':
                continue
            text = message.get('text') or '(empty reply)'
            if message.get('id') == task.get('taskId'):
                original_request = text
            elif message.get('id') == task.get('latestTurnId'):
                refinement_request = text
    parts: list[str] = []
    if current_segment is not None:
        from opendirector.agent.decisions import (
            build_continuation_prompt_block,
            build_execution_prompt_block,
        )
        block = (build_continuation_prompt_block(task, current_segment['decision'])
                 if current_segment['kind'] == 'continuation' else build_execution_prompt_block(task))
        if original_request:
            block += '\n\nOriginal request for this task:\n' + original_request
        if refinement_request:
            block += '\n\nLatest user refinement request for this decision:\n' + refinement_request
        parts.append(block)
    sources = ''
    tombstones: list[dict] = []
    if reference_message:
        sources, tombstones = _render_references(reference_message, assets, directory)
        if sources:
            parts.append('\n\nCurrent task inputs:' + sources)
    return ''.join(parts), sources, tombstones


def _preferences_suffix(preferences: dict | None) -> str:
    if not preferences:
        return ''
    return ('\nUser model preferences for this turn: ' + json.dumps(preferences, ensure_ascii=False)
            + _PREFERENCE_INSTRUCTION)


def stable_context_digest(messages: list[dict], preferences: dict | None) -> str:
    suffix = _preferences_suffix(preferences)
    if suffix and messages:
        last = messages[-1]
        content = last.get('content')
        if isinstance(content, str) and content.endswith(suffix):
            return context_digest([*messages[:-1], {**last, 'content': content[:-len(suffix)]}])
    return context_digest(messages)


def _tombstone_line(entry: dict) -> str:
    tombstone = entry.get('tombstone') if isinstance(entry.get('tombstone'), dict) else {}
    asset_ref = tombstone.get('assetRef') if isinstance(tombstone.get('assetRef'), dict) else {}
    raw_asset = entry.get('asset') if isinstance(entry.get('asset'), dict) else {}
    asset_id = (asset_ref.get('assetId') or asset_ref.get('id') or raw_asset.get('assetId')
                or raw_asset.get('id') or entry.get('assetId') or entry.get('id'))
    name = entry.get('name') or entry.get('id') or 'reference'
    reason = tombstone.get('reason')
    return _safe_line(f'tombstone {name} [{asset_id}]: {reason}')


def _canonical_digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                         default=str).encode('utf-8')
    return 'sha256:' + sha256(payload).hexdigest()


def _summary_basis(turns: list[list[dict]],
                   decisions_by_message: dict[str, dict] | None = None) -> str:
    message_ids = [str(message.get('id')) for turn in turns for message in turn
                   if message.get('id') is not None]
    decisions = {}
    if decisions_by_message:
        for message_id in message_ids:
            if message_id in decisions_by_message:
                decisions[message_id] = decisions_by_message[message_id]
    return _canonical_digest({'turns': turns, 'decisions': decisions})


def _turn_info(turn: list[dict], assets: dict[str, Any], directory: Path | None,
               decisions_by_message: dict[str, dict] | None = None) -> dict:
    user = next((message for message in turn if message.get('role') == 'user'), None)
    assistant = [message for message in turn if message.get('role') == 'assistant']
    raw_user_text = compaction_runtime.redact_credentials(
        user.get('text') if user and isinstance(user.get('text'), str) else '')
    user_text = _first_line(raw_user_text)
    assistant_text = ''
    blocked = []
    tools = []
    tombstones = []
    decision_lines = []
    references = []
    reference_lines = []
    vetoes = []
    checkpoints = []
    for message in turn:
        references.extend(_reference_entries(message, assets, directory))
        for checkpoint in _message_checkpoints(message):
            if checkpoint not in checkpoints:
                checkpoints.append(checkpoint)
    for line in raw_user_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if any(marker in stripped.casefold() for marker in _VETO_MARKERS):
            vetoes.append(stripped)
    for message in assistant:
        text = _first_line(_safe_line(message.get('text')))
        if text:
            assistant_text = text
        status = message.get('status')
        if status in _STATUS_ANNOTATED:
            blocked.append(_safe_line(f'{_first_line(message.get("id"))} {status}: {text or "[interrupted]"}'))
        decision = None
        if decisions_by_message:
            decision = decisions_by_message.get(str(message.get('id')))
        if isinstance(decision, dict) and decision.get('status') == 'completed':
            decision_lines.append(_safe_line(
                f'decision {decision.get("requestId")}: '
                f'questions={_collapsed(decision.get("questions", []), 240)} '
                f'answers={_collapsed(decision.get("answers", {}), 240)}'))
        for tool in message.get('tools') or []:
            if not isinstance(tool, dict):
                continue
            tools.append(tool)
            if tool.get('status') == 'failed':
                blocked.append(_safe_line(_tool_summary_line(tool)))
    for message in turn:
        _, found = _render_references(message, assets, directory)
        tombstones.extend(found)
        for attachment in message.get('assets') or []:
            if not isinstance(attachment, dict):
                continue
            frozen, asset_id, fingerprint, revision, kind = _attachment_frozen(attachment)
            if asset_id is None and fingerprint is None:
                continue
            reference_lines.append(_safe_line(
                f'ref assetId={asset_id} fingerprint={fingerprint} revision={revision} kind={kind}'))
        for raw in message.get('turnReferences') or []:
            if not isinstance(raw, dict):
                continue
            frozen = raw.get('asset') if isinstance(raw.get('asset'), dict) else {}
            asset_id = frozen.get('assetId') or raw.get('assetId')
            fingerprint = frozen.get('fingerprint') or raw.get('fingerprint')
            revision = frozen.get('revision') or raw.get('revision')
            kind = frozen.get('kind') or raw.get('kind')
            if asset_id is None and fingerprint is None:
                continue
            reference_lines.append(_safe_line(
                f'ref assetId={asset_id} fingerprint={fingerprint} revision={revision} kind={kind}'))
    return {'user': user_text, 'assistant': assistant_text, 'blocked': blocked,
            'tools': tools, 'tombstones': tombstones, 'decisions': decision_lines,
            'references': references, 'reference_lines': reference_lines,
            'vetoes': vetoes, 'checkpoints': checkpoints, 'user_id': _turn_user_id(turn)}

def _parse_sections(prior: dict | None) -> dict[str, list[str]]:
    sections = {name: [] for name in SUMMARY_SECTIONS}
    if not isinstance(prior, dict):
        return sections
    raw = prior.get('sections')
    if isinstance(raw, dict):
        for name in SUMMARY_SECTIONS:
            value = raw.get(name)
            if isinstance(value, list):
                sections[name] = [str(item) for item in value if str(item)]
            elif isinstance(value, str):
                sections[name] = [line for line in value.splitlines() if line]
    elif isinstance(prior.get('text'), str):
        sections['Critical Context'] = [prior['text']]
    return sections


def _unique_append(lines: list[str], values: list[str], limit: int) -> list[str]:
    merged = list(lines)
    for value in values:
        if value and value not in merged:
            merged.append(value)
    if limit <= 0:
        return []
    if len(merged) > limit:
        if limit == 1:
            return [f'… {len(merged)} earlier entries omitted']
        head_count = 0 if limit == 2 else max(1, (limit - 1) // 4)
        tail_count = limit - 1 - head_count
        head = merged[:head_count]
        tail = merged[-tail_count:] if tail_count else []
        omitted = len(merged) - head_count - tail_count
        merged = [*head, f'… {omitted} earlier entries omitted', *tail]
    return merged


def _is_empty_assistant(message: dict) -> bool:
    if message.get('role') != 'assistant':
        return False
    if message.get('status') in _STATUS_ANNOTATED:
        return False
    text = message.get('text')
    if isinstance(text, str) and text.strip():
        return False
    if any(isinstance(tool, dict) for tool in message.get('tools') or []):
        return False
    if message.get('assets') or message.get('turnReferences'):
        return False
    return True


def _without_empty_assistants(turn: list[dict]) -> list[dict]:
    return [message for message in turn if not _is_empty_assistant(message)]


def _prior_mandatory_list(prior: dict | None, key: str) -> list[str]:
    mandatory = prior.get('mandatory') if isinstance(prior, dict) else None
    value = mandatory.get(key) if isinstance(mandatory, dict) else None
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _summary_mandatory(prior: dict | None, infos: list[dict], *, snapshot: Any) -> dict:
    prior_mandatory = (prior.get('mandatory')
                       if isinstance(prior, dict) and isinstance(prior.get('mandatory'), dict)
                       else {})
    checkpoints: list[dict] = []
    raw_prior_checkpoints = prior_mandatory.get('providerCheckpoints')
    if isinstance(raw_prior_checkpoints, list):
        for item in raw_prior_checkpoints:
            checkpoint = compaction_runtime.normalize_checkpoint(item)
            if checkpoint is not None and checkpoint not in checkpoints:
                checkpoints.append(checkpoint)
    references = _unique_all(
        _prior_mandatory_list(prior, 'references'),
        [_safe_line(json.dumps(entry, ensure_ascii=False, sort_keys=True))
         for info in infos for entry in info['references']])
    reference_lines = _unique_all(
        _prior_mandatory_list(prior, 'referenceLines'),
        [_safe_line(line) for info in infos for line in info['reference_lines']])
    vetoes = _unique_all(
        _prior_mandatory_list(prior, 'vetoes'),
        [_safe_line(veto) for info in infos for veto in info['vetoes']])
    tombstones = _unique_all(
        _prior_mandatory_list(prior, 'tombstones'),
        [_safe_line(_tombstone_line(entry))
         for info in infos for entry in info['tombstones']])
    for info in infos:
        for checkpoint in info['checkpoints']:
            if checkpoint not in checkpoints:
                checkpoints.append(checkpoint)
    if snapshot is not None:
        unfinished_jobs = []
        for job in getattr(snapshot, 'jobs', ()) or ():
            if getattr(job, 'status', None) not in {'queued', 'running'}:
                continue
            spec = getattr(getattr(job, 'inputSnapshot', None), 'spec', None)
            unfinished_jobs.append(_safe_line(
                f'unfinished job {getattr(job, "id", None)}: status={getattr(job, "status", None)}; '
                f'phase={getattr(job, "phase", None)}; specId={getattr(spec, "id", None)}'))
        unfinished_jobs = _unique_all(unfinished_jobs)
    else:
        unfinished_jobs = _prior_mandatory_list(prior, 'unfinishedJobs')
    return {
        'references': references,
        'referenceLines': reference_lines,
        'vetoes': vetoes,
        'unfinishedJobs': unfinished_jobs,
        'tombstones': tombstones,
        'providerCheckpoints': checkpoints,
    }


def _build_summary(prior: dict | None, turns: list[list[dict]], *, total_turns: int,
                   assets: dict[str, Any], directory: Path | None,
                   conversation_id: UUID | None,
                   decisions_by_message: dict[str, dict] | None = None,
                   revalidation_turns: list[list[dict]] | None = None,
                   snapshot: Any = None, omit_empty: bool = False,
                   legacy: bool = False) -> tuple[dict, bool]:
    sections = _parse_sections(prior)
    for name in SUMMARY_SECTIONS:
        sections[name] = [_safe_line(line) for line in sections[name]]
    prepared_turns = [
        _without_empty_assistants(turn) if omit_empty and not legacy else turn
        for turn in turns]
    infos = [_turn_info(turn, assets, directory, decisions_by_message) for turn in prepared_turns]
    basis_turns = revalidation_turns if revalidation_turns is not None else turns
    basis = _summary_basis(basis_turns, decisions_by_message)
    new_goal = next((info['user'] for info in infos if info['user']), '')
    if sections['Goal'] == [] and new_goal:
        sections['Goal'] = [new_goal]
    mandatory = None
    if legacy:
        constraints = []
        for info in infos:
            text = info['user']
            lowered = text.casefold()
            if text and any(marker in lowered for marker in _LEGACY_VETO_MARKERS):
                constraints.append(text)
        sections['Constraints & Preferences'] = _unique_append(
            sections['Constraints & Preferences'], constraints, 16)
    else:
        mandatory_infos = (infos if revalidation_turns is None else [
            _turn_info(turn, assets, directory, decisions_by_message)
            for turn in revalidation_turns])
        mandatory = _summary_mandatory(prior, mandatory_infos, snapshot=snapshot)
        sections['Constraints & Preferences'] = _unique_all(
            sections['Constraints & Preferences'], mandatory['vetoes'])
    progress = []
    if legacy:
        for info in infos:
            if info['user'] or info['assistant']:
                progress.append(f'u: {info["user"]} | a: {info["assistant"] or "[no reply]"}')
    else:
        for info in infos:
            if info['user'] and info['assistant']:
                progress.append(f'u: {info["user"]} | a: {info["assistant"]}')
            elif info['user']:
                progress.append(f'u: {info["user"]}')
            elif info['assistant']:
                progress.append(f'a: {info["assistant"]}')
    sections['Progress(Done·In Progress·Blocked)'] = _unique_append(
        sections['Progress(Done·In Progress·Blocked)'], progress, 24)
    decisions = [info['assistant'] for info in infos if info['assistant']]
    decision_answers = [line for info in infos for line in info['decisions']]
    sections['Key Decisions'] = _unique_append(
        sections['Key Decisions'], [*decisions, *decision_answers], 16)
    blocked = [line for info in infos for line in info['blocked']]
    sections['Progress(Done·In Progress·Blocked)'] = _unique_append(
        sections['Progress(Done·In Progress·Blocked)'],
        [f'blocked: {line}' for line in blocked], 28)
    if infos and infos[-1]['user']:
        sections['Next Steps'] = [infos[-1]['user']]
    if legacy:
        if revalidation_turns is not None:
            ledger_entries = []
            for turn in revalidation_turns:
                for message in turn:
                    ledger_entries.extend(_reference_entries(message, assets, directory))
            ledger_lines = []
            seen_ledger = set()
            for entry in ledger_entries:
                line = _safe_line(json.dumps(entry, ensure_ascii=False, sort_keys=True))
                if line not in seen_ledger:
                    seen_ledger.add(line)
                    ledger_lines.append(line)
            sections['Reference Ledger'] = _unique_append([], ledger_lines, 24)
        else:
            ledger_lines = [_safe_line(json.dumps(entry, ensure_ascii=False, sort_keys=True))
                            for info in infos for entry in info['references']]
            sections['Reference Ledger'] = _unique_append(
                sections['Reference Ledger'], ledger_lines, 24)
        critical = [_safe_line(_tool_summary_line(tool))
                    for info in infos for tool in info['tools']]
        if revalidation_turns is not None:
            sections['Critical Context'] = [
                line for line in sections['Critical Context'] if not line.startswith('tombstone ')
            ]
            critical_tombstones = []
            for turn in revalidation_turns:
                for message in turn:
                    _, found = _render_references(message, assets, directory)
                    critical_tombstones.extend(_tombstone_line(entry) for entry in found)
        else:
            critical_tombstones = [_tombstone_line(entry)
                                   for info in infos for entry in info['tombstones']]
        critical.extend(critical_tombstones)
        sections['Critical Context'] = _unique_append(
            sections['Critical Context'], critical, 24)
    else:
        sections['Reference Ledger'] = _unique_all(
            [_safe_line(line) for line in sections['Reference Ledger']
             if not line.startswith('… ')],
            mandatory['references'])
        old_mandatory_lines = set(_prior_mandatory_list(prior, 'referenceLines')) \
            | set(_prior_mandatory_list(prior, 'tombstones')) \
            | set(_prior_mandatory_list(prior, 'unfinishedJobs'))
        prior_optional = [
            line for line in sections['Critical Context']
            if line not in old_mandatory_lines and not line.startswith((
                '… ', 'ref assetId=', 'tombstone ', 'unfinished job ', 'provider checkpoint '))
        ]
        tool_lines = [_safe_line(_tool_summary_line(tool))
                      for info in infos for tool in info['tools']]
        optional = _unique_append(prior_optional, tool_lines, 48)
        mandatory_critical = _unique_all(
            mandatory['referenceLines'], mandatory['tombstones'], mandatory['unfinishedJobs'])
        sections['Critical Context'] = _unique_all(optional, mandatory_critical)
    through = next((info['user_id'] for info in reversed(infos) if info['user_id']), None)
    if through is None and isinstance(prior, dict):
        through = prior.get('throughTurnId')
    previous_count = int((prior or {}).get('turnCount') or 0) if isinstance(prior, dict) else 0
    count = (max(previous_count, total_turns) if through == (prior or {}).get('throughTurnId')
             else max(previous_count + len(infos), total_turns))
    seed = conversation_id or UUID(int=0)
    try:
        through_id = str(UUID(str(through))) if through else str(UUID(int=0))
    except (TypeError, ValueError):
        through_id = str(through)
    summary_id = str(uuid5(seed, f'summary:{through_id}:{basis}'))
    stored_sections = {name: '\n'.join(sections[name]) for name in SUMMARY_SECTIONS}
    summary = {
        'id': summary_id,
        'version': 2 if legacy else 3,
        'basis': basis,
        'throughTurnId': str(through) if through else None,
        'turnCount': count,
        'sections': stored_sections,
    }
    if mandatory is not None:
        summary['mandatory'] = mandatory
    changed = not isinstance(prior, dict) or prior.get('id') != summary_id \
        or prior.get('basis') != basis or prior.get('sections') != stored_sections \
        or (mandatory is not None and prior.get('mandatory') != mandatory)
    return summary, changed


def _render_summary_sections(sections: dict[str, list[str]]) -> str:
    lines = ['Rolling summary checkpoint:']
    for name in SUMMARY_SECTIONS:
        lines.append(f'[{name}]\n' + '\n'.join(sections.get(name, [])))
    return '\n'.join(lines)


def _summary_mandatory_map(mandatory: object, *, scope: dict | None = None) -> dict[str, list[str]]:
    if not isinstance(mandatory, dict):
        return {}

    def mandatory_strings(key: str) -> list[str]:
        value = mandatory.get(key)
        return [_safe_line(item) for item in value
                if isinstance(item, str) and item] if isinstance(value, list) else []

    checkpoint_lines = []
    raw_checkpoints = mandatory.get('providerCheckpoints')
    if isinstance(raw_checkpoints, list):
        for item in raw_checkpoints:
            checkpoint = compaction_runtime.normalize_checkpoint(item)
            if checkpoint is None or not compaction_runtime.checkpoint_scope_matches(checkpoint, scope):
                continue
            line = compaction_runtime.checkpoint_line(checkpoint)
            if line not in checkpoint_lines:
                checkpoint_lines.append(line)
    return {
        'Constraints & Preferences': _unique_all(mandatory_strings('vetoes')),
        'Reference Ledger': _unique_all(mandatory_strings('references')),
        'Critical Context': _unique_all(
            mandatory_strings('referenceLines'), mandatory_strings('tombstones'),
            mandatory_strings('unfinishedJobs'), checkpoint_lines),
    }


def mandatory_ledger_text(summary: dict | None, *, scope: dict | None = None) -> str | None:
    mandatory = summary.get('mandatory') if isinstance(summary, dict) else None
    mandatory_map = _summary_mandatory_map(mandatory, scope=scope)
    lines = ['Mandatory summary ledger:']
    for name in ('Constraints & Preferences', 'Reference Ledger', 'Critical Context'):
        entries = mandatory_map.get(name, [])
        if entries:
            lines.append(f'[{name}]')
            lines.extend(entries)
    return '\n'.join(lines) if len(lines) > 1 else None


def _summary_text(summary: dict, *, limit: int | None = None,
                  scope: dict | None = None) -> str:
    sections = summary.get('sections') if isinstance(summary, dict) else None
    mandatory = summary.get('mandatory') if isinstance(summary, dict) else None
    if isinstance(sections, dict) and isinstance(mandatory, dict):
        lines_by_section: dict[str, list[str]] = {}
        for name in SUMMARY_SECTIONS:
            value = sections.get(name)
            if isinstance(value, list):
                values = [str(item) for item in value if str(item)]
            elif isinstance(value, str):
                values = [line for line in value.splitlines() if line]
            elif value is None:
                values = []
            else:
                values = [str(value)]
            lines_by_section[name] = [_safe_line(line) for line in values]
        mandatory_map = _summary_mandatory_map(mandatory, scope=scope)
        mandatory_sets: dict[str, set[str]] = {}
        for name in SUMMARY_SECTIONS:
            extra = mandatory_map.get(name, [])
            current = lines_by_section[name]
            for item in extra:
                if item not in current:
                    current.append(item)
            mandatory_sets[name] = set(extra)
        if limit is None:
            return _render_summary_sections(lines_by_section)
        rendered = _render_summary_sections(lines_by_section)
        if len(rendered.encode('utf-8')) <= limit:
            return rendered
        chosen: dict[str, list[bool]] = {
            name: [line in mandatory_sets[name] for line in lines_by_section[name]]
            for name in SUMMARY_SECTIONS
        }

        def render_chosen() -> str:
            return _render_summary_sections({
                name: [line for line, keep in zip(lines_by_section[name], chosen[name]) if keep]
                for name in SUMMARY_SECTIONS
            })

        minimal = render_chosen()
        if len(minimal.encode('utf-8')) > limit:
            raise compaction_runtime.SummaryBudgetError('summary exceeded context budget')
        for name in SUMMARY_SECTIONS:
            for index, line in enumerate(lines_by_section[name]):
                if chosen[name][index]:
                    continue
                chosen[name][index] = True
                candidate = render_chosen()
                if len(candidate.encode('utf-8')) <= limit:
                    continue
                chosen[name][index] = False
        return render_chosen()
    lines = ['Rolling summary checkpoint:']
    if isinstance(sections, dict):
        for name in SUMMARY_SECTIONS:
            value = sections.get(name)
            if isinstance(value, list):
                value = '\n'.join(str(item) for item in value)
            elif value is None:
                value = ''
            lines.append(f'[{name}]\n{_safe_line(value)}')
    elif isinstance(summary, dict) and summary.get('text'):
        lines.append(_safe_line(summary['text']))
    text = '\n'.join(lines)
    if limit is not None:
        encoded = text.encode('utf-8')
        if len(encoded) > limit:
            if limit <= 0:
                return ''
            ellipsis = '…'.encode('utf-8')
            budget = limit - len(ellipsis)
            if budget <= 0:
                return encoded[:limit].decode('utf-8', errors='ignore')
            return encoded[:budget].decode('utf-8', errors='ignore') + '…'
    return text

def _summary_ref(summary: dict | None) -> dict | None:
    if not summary:
        return None
    return {
        'id': summary.get('id'),
        'throughTurnId': summary.get('throughTurnId'),
        'turnCount': summary.get('turnCount'),
    }


def _state_payload(snapshot: Any) -> dict | None:
    if snapshot is None:
        return None
    unfinished = [job for job in snapshot.jobs if job.status in {'queued', 'running'}]
    specs = list(snapshot.generationSpecs)
    if not unfinished and not specs:
        return None
    jobs = [{
        'id': str(job.id),
        'kind': job.execution.kind,
        'status': job.status,
        'phase': job.phase,
        'specId': str(job.inputSnapshot.spec.id),
        'originItemId': str(job.originItemId) if job.originItemId else None,
        'externalTaskId': job.externalTaskId,
    } for job in unfinished]
    compact_specs = [{
        'id': str(spec.id),
        'kind': spec.kind,
        'purpose': spec.purpose,
        'modelConfigId': str(spec.modelConfigId) if spec.modelConfigId else None,
        'prompt': _collapsed(spec.prompt, 160),
        'currentResultId': str(spec.currentResultId) if spec.currentResultId else None,
    } for spec in specs[:25]]
    return {
        'unfinishedJobs': jobs,
        'specs': compact_specs,
        'eventCursor': snapshot.eventCursor,
        'changeCursor': snapshot.eventCursor,
    }


def _state_message(snapshot: Any) -> dict | None:
    payload = _state_payload(snapshot)
    if payload is None:
        return None
    return {'role': 'system',
            'content': _safe_line(
                'Unfinished work state: ' + json.dumps(payload, ensure_ascii=False))}


def _estimate(messages: list[dict], reserve: int) -> int:
    return estimate_context(messages).bytes + reserve


def _layer_stats(messages: list[dict], layer_of: list[tuple[str, int]], system_bytes: int) -> tuple[dict, int]:
    totals = {name: 0 for name in LAYER_ORDER}
    totals['system'] += system_bytes
    for message, (layer, ref_bytes) in zip(messages, layer_of):
        size = len(json.dumps(message, ensure_ascii=False).encode('utf-8'))
        refs = min(max(0, ref_bytes), size)
        totals[layer] += size - refs
        totals['references'] += refs
    denominator = sum(totals.values()) or 1
    layers = {}
    for name in LAYER_ORDER:
        value = totals[name]
        share = round(value / denominator, 6)
        layers[name] = {'bytes': value, 'tokens': value // 4, 'share': share, 'ratio': share}
    return layers, denominator


def select_context(history: list[dict], *, snapshot: Any, assets: dict[str, Any],
                   directory: Path | None, preferences: dict | None, runtime: str,
                   reserve: int = 0, budget: int | None = None,
                   prior_summaries: list[dict] | None = None,
                   conversation_id: UUID | None = None,
                   recent_turns: int = DEFAULT_RECENT_TURNS,
                   decisions_by_message: dict[str, dict] | None = None,
                   current_segment: dict | None = None,
                   reference_message: dict | None = None,
                   compaction: CompactionConfig | None = None) -> Selection:
    if current_segment is None and (not history or history[-1].get('role') != 'user'):
        raise ValueError('history must end at the current user message')
    if current_segment is None:
        current = history[-1]
        historical_source = history[:-1]
    else:
        current = {'role': 'user', 'text': '', 'status': 'complete'}
        historical_source = list(history)
    config = compaction_runtime.compaction_config() if compaction is None else compaction
    historical = _group_turns([
        message for message in historical_source
        if message.get('status') not in {'queued', 'cancelled', 'streaming'}
    ])
    reference_id = (reference_message or {}).get('id')
    current_id = current.get('id')
    current_is_last = reference_id is not None and reference_id == current_id
    trailing, segment_references, segment_tombstones = _segment_and_reference_content(
        history, current_segment, reference_message, assets, directory, current_is_last)
    if trailing:
        current = {**current, 'text': (current.get('text') or '') + trailing}
    current_revision_drift = bool(current.get('revisionOf')) if current_segment is None else False
    current_rendered = _render_message(current, full_tools=False, assets=assets,
                                       directory=directory,
                                       decisions_by_message=decisions_by_message)
    current_content = _safe_line(
        current_rendered['message']['content'] + _preferences_suffix(preferences))
    current_message = {'role': 'user', 'content': current_content}
    scope_model: dict[str, Any] = {
        'modelConfigId': current.get('modelConfigId'),
        'model': current.get('model'),
        'runtimeModel': current.get('runtimeModel'),
    }
    for key, value in list(scope_model.items()):
        if value is not None:
            continue
        for candidate in reversed(historical_source):
            if isinstance(candidate, dict) and candidate.get(key) is not None:
                scope_model[key] = candidate.get(key)
                break
    scope = {'provider': str(current.get('runtime') or runtime), **scope_model}
    current_refs_bytes = (len(current_rendered['references'].encode('utf-8'))
                          + len(segment_references.encode('utf-8')))
    current_tombstones = [*current_rendered['tombstones'], *segment_tombstones]
    events: list[dict] = []
    native_mode = config.mode in compaction_runtime.NATIVE_COMPACTION_MODES
    local_mode = config.mode == 'local'
    disabled = config.mode in {'off', 'disabled', 'none'} or (
        not local_mode and not native_mode) or not config.window_known \
        or not config.output_reserve_known
    fallback_reason = compaction_runtime.provider_change(history) if native_mode else None
    delegated_native = native_mode and fallback_reason is None
    active_local = not disabled and not delegated_native
    local_event = None
    if fallback_reason:
        local_event = compaction_runtime.compaction_event(
            source='local', phase='fallback', harness=runtime, reason=fallback_reason,
            evidence={'source': 'local', 'mode': 'native', 'fallbackReason': fallback_reason},
            session_rebuild=True, counted=False)

    def turn_tokens(turn: list[dict]) -> int:
        records = _render_turn(turn, full_tools=False, assets=assets, directory=directory,
                               decisions_by_message=decisions_by_message)
        return estimate_context([record['message'] for record in records]).tokens

    basis_invalidated = False
    prior = None if delegated_native else (prior_summaries[-1] if prior_summaries else None)
    if prior is not None and not isinstance(prior, dict):
        prior = None
    prior_through = prior.get('throughTurnId') if prior else None
    covered = None
    if prior_through:
        covered = next((index for index, turn in enumerate(historical)
                        if _turn_user_id(turn) == str(prior_through)), None)
        if covered is None:
            prior = None
            basis_invalidated = True
        else:
            expected_basis = _summary_basis(historical[:covered + 1], decisions_by_message)
            if 'basis' in prior or prior.get('version') in {2, 3}:
                if prior.get('basis') != expected_basis:
                    prior = None
                    covered = None
                    basis_invalidated = True
    base_cutoff = covered + 1 if covered is not None else 0
    prior_through_before = prior.get('throughTurnId') if isinstance(prior, dict) else None
    keep_count = None
    retained_tokens = None
    if active_local:
        keep_count = compaction_runtime.keep_turn_count(
            historical, config.effective_keep_tokens(), measure=turn_tokens)
        candidate_cutoff = len(historical) - (keep_count or 0)
        retained_window = [current_message]
        if prior is not None:
            retained_window.insert(0, {'role': 'system', 'content': _summary_text(prior, scope=scope)})
        for turn in historical[base_cutoff:]:
            retained_window.extend(record['message'] for record in _render_turn(
                turn, full_tools=False, assets=assets, directory=directory,
                decisions_by_message=decisions_by_message))
        retained_tokens = estimate_context(retained_window).tokens
        threshold_reached = compaction_runtime.should_compact(retained_tokens, config)
        keep_blocks_compaction = (
            not fallback_reason and threshold_reached and candidate_cutoff <= base_cutoff)
    else:
        candidate_cutoff = len(historical)
        threshold_reached = False
        keep_blocks_compaction = False
    triggered = threshold_reached and not keep_blocks_compaction
    if delegated_native:
        cutoff = 0
    elif keep_blocks_compaction:
        cutoff = base_cutoff
    elif triggered or fallback_reason:
        cutoff = max(base_cutoff, len(historical) - (keep_count or 0))
    elif active_local:
        cutoff = base_cutoff
    else:
        cutoff = max(base_cutoff, max(0, len(historical) - max(0, recent_turns)))
    cutoff = max(0, min(cutoff, len(historical)))
    summary_turns = historical[:cutoff]
    recent = historical[cutoff:]
    if covered is not None:
        turns_to_summarize = historical[covered + 1:cutoff] if covered + 1 < cutoff else []
    else:
        turns_to_summarize = list(summary_turns)
    summary = None
    summary_changed = False
    summary_revalidation_turns = list(summary_turns)
    summary_failure = None
    mandatory_fallback = None
    omitted_turns = list(summary_turns)
    compaction_counted = False

    def local_compaction_success(event: dict) -> bool:
        return event.get('source') == 'local' and (
            event.get('type') == 'session.rebuild'
            or (event.get('type') == 'compaction'
                and event.get('phase') in {'compacted', 'fallback'}))

    def fallback_ledger(source_obj: dict | None) -> str | None:
        ledger = mandatory_ledger_text(source_obj, scope=scope)
        if not disabled:
            infos = [_turn_info(turn, assets, directory, decisions_by_message)
                     for turn in omitted_turns]
            mandatory = _summary_mandatory(source_obj, infos, snapshot=snapshot)
            ledger = mandatory_ledger_text({'mandatory': mandatory}, scope=scope) or ledger
        return ledger

    def fail_summary(error: Exception) -> None:
        nonlocal summary, summary_changed, summary_failure, local_event, compaction_counted
        nonlocal mandatory_fallback
        source = summary if isinstance(summary, dict) else prior
        ledger = fallback_ledger(source)
        if ledger:
            mandatory_fallback = ledger
        summary = None
        summary_changed = False
        local_event = None
        compaction_counted = False
        if summary_failure is not None:
            return
        if disabled:
            summary_failure = {}
            return
        summary_failure = compaction_runtime.failure_event(runtime=runtime, error=error)
        events[:] = [event for event in events if not local_compaction_success(event)]
        events.append(summary_failure)

    def build_summary(prior_obj, turns, total_turns, *, revalidation_turns=None):
        nonlocal summary_failure
        if summary_failure is not None:
            return None, False
        try:
            built, changed = _build_summary(
                prior_obj, turns, total_turns=total_turns, assets=assets,
                directory=directory, conversation_id=conversation_id,
                decisions_by_message=decisions_by_message,
                revalidation_turns=revalidation_turns,
                snapshot=snapshot, omit_empty=active_local,
                legacy=disabled)
            problem = compaction_runtime.summary_problem(built)
            if problem:
                raise ValueError(problem)
            return built, changed
        except Exception as error:
            fail_summary(error)
            return None, False

    if not delegated_native and (summary_turns or prior is not None):
        summary, summary_changed = build_summary(
            prior, turns_to_summarize,
            len(summary_turns) or int((prior or {}).get('turnCount') or 0),
            revalidation_turns=summary_turns if summary_turns else None)
    local_success = summary_failure is None and isinstance(summary, dict)
    boundary_advanced = (
        isinstance(summary, dict) and cutoff > base_cutoff
        and (prior is None or prior_through_before is None
             or summary.get('throughTurnId') != prior_through_before))
    if fallback_reason and local_success and local_event is not None and boundary_advanced:
        evidence = {
            'source': 'local',
            'mode': config.mode,
            'bufferTokens': config.effective_buffer_tokens(),
            'keepTokens': config.effective_keep_tokens(),
            'effectiveWindowTokens': config.effective_window_tokens,
            'summaryId': summary.get('id'),
            'throughTurnId': summary.get('throughTurnId'),
            'turnCount': summary.get('turnCount'),
        }
        local_event['phase'] = 'compacted'
        local_event['reason'] = fallback_reason
        local_event['counted'] = True
        local_event['evidence'].update(evidence)
        local_event['beforeTokens'] = retained_tokens
        events.append(local_event)
        events.append(compaction_runtime.session_rebuild_event(
            source='local', harness=runtime, reason=local_event['reason'],
            evidence=dict(local_event['evidence'])))
        compaction_counted = True
    elif triggered and local_success and boundary_advanced:
        evidence = {
            'source': 'local',
            'mode': config.mode,
            'bufferTokens': config.effective_buffer_tokens(),
            'keepTokens': config.effective_keep_tokens(),
            'effectiveWindowTokens': config.effective_window_tokens,
            'summaryId': summary.get('id'),
            'throughTurnId': summary.get('throughTurnId'),
            'turnCount': summary.get('turnCount'),
        }
        local_event = compaction_runtime.compaction_event(
            source='local', phase='compacted', harness=runtime, reason='buffer',
            evidence=evidence, session_rebuild=True, counted=True,
            before_tokens=retained_tokens)
        events.append(local_event)
        events.append(compaction_runtime.session_rebuild_event(
            source='local', harness=runtime, reason=local_event['reason'],
            evidence=dict(local_event['evidence'])))
        compaction_counted = True
    system_bytes = len(runtime_instructions(runtime).encode('utf-8'))
    state_msg = _state_message(snapshot)
    limit = context_budget_bytes() if budget is None else budget
    reserved = max(0, reserve)
    degradation: list[str] = []
    dropped_recent = 0

    def assemble(recent_list: list[list[dict]], *, full_latest: bool,
                 summary_obj: dict | None, summary_limit: int | None,
                 state: dict | None, current_obj: dict = current_message,
                 current_refs: int = current_refs_bytes,
                 note_turns: int = 0, include_note: bool = True) -> tuple[list[dict], list[tuple[str, int]], int, int]:
        messages: list[dict] = []
        tags: list[tuple[str, int]] = []
        tombstones = len(current_tombstones)
        recent_tombstones = 0
        if state is not None:
            messages.append(state)
            tags.append(('state', 0))
        if summary_obj is not None:
            text = _summary_text(summary_obj, limit=summary_limit, scope=scope)
            if text:
                messages.append({'role': 'system', 'content': text})
                tags.append(('summary', 0))
                tombstones += sum(1 for line in text.splitlines()
                                  if line.startswith('tombstone '))
        elif mandatory_fallback:
            messages.append({'role': 'system', 'content': mandatory_fallback})
            tags.append(('summary', 0))
            tombstones += sum(1 for line in mandatory_fallback.splitlines()
                              if line.startswith('tombstone '))
        for index, turn in enumerate(recent_list):
            is_latest = full_latest and index == len(recent_list) - 1
            rendered_turn = _without_empty_assistants(turn) if active_local else turn
            for record in _render_turn(rendered_turn, full_tools=is_latest, assets=assets,
                                       directory=directory,
                                       decisions_by_message=decisions_by_message):
                messages.append(record['message'])
                tags.append(('recent', len(record['references'].encode('utf-8'))))
                tombstones += len(record['tombstones'])
                recent_tombstones += len(record['tombstones'])
        final_current = dict(current_obj)
        if note_turns and include_note:
            note = omitted_note(note_turns)
            content = final_current.get('content')
            final_current['content'] = note if content is None else f'{note}\n{content}'
        messages.append(final_current)
        tags.append(('current', current_refs))
        return messages, tags, tombstones, recent_tombstones

    def compaction_stats() -> dict:
        return {
            **config.as_dict(),
            'triggered': bool(compaction_counted and summary_failure is None),
            'fallback': fallback_reason,
            'events': [dict(event) for event in events],
        }

    def finish(messages: list[dict], tags: list[tuple[str, int]], strategy: str,
               tombstones: int, recent_tombstones: int) -> Selection:
        estimate = estimate_context(messages)
        if local_event is not None and (local_event.get('phase') == 'compacted'
                                        or local_event.get('phase') == 'fallback'):
            local_event['afterTokens'] = estimate.tokens
        layers, _ = _layer_stats(messages, tags, system_bytes)
        omitted = len(summary_turns) + dropped_recent
        total_bytes = estimate.bytes + system_bytes
        counted_rebuild_event = any(
            event.get('type') == 'session.rebuild' and event.get('source') == 'local'
            for event in events)
        rebuild_reasons: list[str] = []
        if basis_invalidated:
            rebuild_reasons.append('basis_invalidated')
        if recent_tombstones:
            rebuild_reasons.append('tombstones')
        if current_revision_drift:
            rebuild_reasons.append('revision_drift')
        if counted_rebuild_event:
            rebuild_reasons.append('session_rebuild')
        for item in degradation:
            reason = f'degradation:{item}'
            if reason not in rebuild_reasons:
                rebuild_reasons.append(reason)
        stats = {
            'bytes': estimate.bytes,
            'systemBytes': system_bytes,
            'totalBytes': total_bytes,
            'tokensEstimate': estimate.tokens,
            'omittedTurns': omitted,
            'reserve': reserved,
            'limit': limit,
            'layers': layers,
            'layerOrder': list(LAYER_ORDER),
            'strategy': strategy,
            'degradation': list(degradation),
            'recentTurns': len(recent),
            'summaryTurns': len(summary_turns) + dropped_recent,
            'summaryRef': _summary_ref(summary),
            'tombstones': tombstones,
            'compaction': compaction_stats(),
            'compactionEvents': [dict(event) for event in events],
            'rebuildReasons': list(rebuild_reasons),
        }
        if disabled:
            rebuild = bool(degradation or basis_invalidated or recent_tombstones
                           or current_revision_drift or summary_failure is not None)
        else:
            rebuild = bool(rebuild_reasons)
        summary_message = next((message['content'] for message in messages
                                if message.get('role') == 'system'
                                and str(message.get('content', '')).startswith('Rolling summary checkpoint:')), None)
        state_message = next((message['content'] for message in messages
                              if message.get('role') == 'system'
                              and str(message.get('content', '')).startswith('Unfinished work state: ')), None)
        return Selection(messages=messages, stats=stats, summary=summary, summary_ref=_summary_ref(summary),
                         summary_changed=summary_changed, rebuild=rebuild,
                         context_fingerprint=stable_context_digest(messages, preferences),
                         compaction_events=tuple(dict(event) for event in events),
                         summary_message=summary_message, state_message=state_message,
                         mandatory_ledger=(
                             mandatory_ledger_text(summary, scope=scope)
                             if summary is not None else mandatory_fallback))

    def over(messages: list[dict]) -> bool:
        estimate = estimate_context(messages)
        if estimate.bytes + system_bytes + reserved > limit:
            return True
        if not disabled and config.window_known and config.effective_window_tokens > 0:
            token_total = (estimate.tokens + system_bytes // 4 + reserved // 4
                           + max(0, config.output_reserve_tokens))
            if token_total > config.effective_window_tokens:
                return True
        return False

    full_latest = True
    if summary:
        strategy = 'summary'
    elif summary_failure is not None:
        strategy = 'shrunk_recent' if recent else 'current_only'
    else:
        strategy = 'full'
    initial_note_turns = 0 if summary is not None else len(summary_turns)
    messages, tags, tombstones, recent_tombstones = assemble(
        recent, full_latest=full_latest, summary_obj=summary,
        summary_limit=None, state=state_msg, note_turns=initial_note_turns)
    if not over(messages):
        return finish(messages, tags, strategy, tombstones, recent_tombstones)
    if recent:
        latest_turn = recent[-1]
        if any(message.get('role') == 'assistant' and message.get('tools') for message in latest_turn):
            full_latest = False
            degradation.append('folded_tools')
            messages, tags, tombstones, recent_tombstones = assemble(
                recent, full_latest=full_latest, summary_obj=summary,
                summary_limit=None, state=state_msg,
                note_turns=initial_note_turns)
            if not over(messages):
                return finish(messages, tags, 'folded_tools', tombstones, recent_tombstones)
    while recent:
        dropped = recent.pop(0)
        omitted_turns.append(dropped)
        dropped_recent += 1
        if summary is not None:
            summary_revalidation_turns.append(dropped)
            built, changed = build_summary(
                summary, [dropped],
                len(summary_turns) + dropped_recent,
                revalidation_turns=summary_revalidation_turns)
            if built is not None:
                summary = built
            summary_changed = summary_changed or changed
        if not disabled and summary is None and summary_failure is not None:
            ledger = fallback_ledger(prior)
            if ledger:
                mandatory_fallback = ledger
        if 'shrunk_recent' not in degradation:
            degradation.append('shrunk_recent')
        note_turns = 0 if summary is not None else len(summary_turns) + dropped_recent
        messages, tags, tombstones, recent_tombstones = assemble(recent, full_latest=full_latest, summary_obj=summary,
                                              summary_limit=None, state=state_msg, note_turns=note_turns)
        if not over(messages):
            return finish(messages, tags, 'shrunk_recent', tombstones, recent_tombstones)
    if summary is not None:
        full_text = _summary_text(summary, scope=scope)
        full_bytes = len(full_text.encode('utf-8'))
        lengths = []
        size = full_bytes // 2
        while size > 0:
            lengths.append(size)
            size //= 2
        lengths.extend([256, 128])
        for cap in lengths:
            if cap >= full_bytes:
                continue
            if 'compressed_summary' not in degradation:
                degradation.append('compressed_summary')
            try:
                messages, tags, tombstones, recent_tombstones = assemble(
                    [], full_latest=full_latest, summary_obj=summary,
                    summary_limit=cap, state=state_msg)
            except compaction_runtime.SummaryBudgetError:
                break
            if not over(messages):
                return finish(messages, tags, 'compressed_summary', tombstones, recent_tombstones)
    mandatory_summary_failed = False
    if summary is not None:
        mandatory_summary_failed = isinstance(summary.get('mandatory'), dict)
        degradation.append('mandatory_summary_exceeded' if mandatory_summary_failed else 'dropped_summary')
        fail_summary(ValueError('summary exceeded context budget'))
        summary = None
        summary_changed = False
    if not mandatory_summary_failed and state_msg is not None:
        note_turns = len(summary_turns) + dropped_recent
        messages, tags, tombstones, recent_tombstones = assemble([], full_latest=full_latest, summary_obj=None,
                                              summary_limit=None, state=state_msg,
                                              note_turns=note_turns)
        if not over(messages):
            if note_turns and not dropped_recent and 'current_only' not in degradation:
                degradation.append('current_only')
            return finish(messages, tags,
                          'shrunk_recent' if dropped_recent
                          else ('current_only' if note_turns else 'full'), tombstones, recent_tombstones)
        degradation.append('dropped_state')
    fallback_tombstones = (
        sum(1 for line in mandatory_fallback.splitlines()
            if line.startswith('tombstone '))
        if mandatory_fallback else 0)
    bare_tags = ([('summary', 0)] if mandatory_fallback else []) + [
        ('current', current_refs_bytes)]
    bare_messages = ([{'role': 'system', 'content': mandatory_fallback}]
                     if mandatory_fallback else []) + [current_message]
    note_turns = len(summary_turns) + dropped_recent
    if not mandatory_summary_failed and not over(bare_messages):
        for include_note in (True, False):
            if not note_turns and include_note:
                continue
            messages, tags, tombstones, recent_tombstones = assemble([], full_latest=full_latest, summary_obj=None,
                                                  summary_limit=None, state=None, note_turns=note_turns,
                                                  include_note=include_note)
            if not over(messages):
                if note_turns and 'current_only' not in degradation:
                    degradation.append('current_only')
                return finish(messages, tags, 'current_only' if note_turns else strategy, tombstones, recent_tombstones)
        if note_turns == 0:
            messages, tags, tombstones, recent_tombstones = assemble([], full_latest=full_latest, summary_obj=None,
                                                  summary_limit=None, state=None)
            return finish(messages, tags, strategy, tombstones, recent_tombstones)
    estimate = estimate_context(bare_messages)
    total_bytes = estimate.bytes + system_bytes
    layers, _ = _layer_stats(bare_messages, bare_tags, system_bytes)
    rebuild_reasons = []
    if basis_invalidated:
        rebuild_reasons.append('basis_invalidated')
    if len(current_tombstones):
        rebuild_reasons.append('tombstones')
    if current_revision_drift:
        rebuild_reasons.append('revision_drift')
    for item in degradation:
        reason = f'degradation:{item}'
        if reason not in rebuild_reasons:
            rebuild_reasons.append(reason)
    stats = {
        'bytes': estimate.bytes,
        'systemBytes': system_bytes,
        'totalBytes': total_bytes,
        'tokensEstimate': estimate.tokens,
        'omittedTurns': len(summary_turns) + dropped_recent,
        'reserve': reserved,
        'limit': limit,
        'layers': layers,
        'layerOrder': list(LAYER_ORDER),
        'strategy': 'budget_exceeded',
        'degradation': list(degradation),
        'recentTurns': 0,
        'summaryTurns': len(summary_turns) + dropped_recent,
        'summaryRef': None,
        'tombstones': len(current_tombstones) + fallback_tombstones,
        'compaction': compaction_stats(),
        'compactionEvents': [dict(event) for event in events],
        'rebuildReasons': rebuild_reasons,
    }
    raise ContextBudgetError(budget_error_message(stats), stats)
