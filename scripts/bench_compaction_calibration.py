"""Run deterministic and explicitly approved provider compaction calibration."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from uuid import UUID, uuid5

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'packages/core/src'), str(HERE / 'apps/api/src')]

from fastapi.testclient import TestClient
from opendirector.agent import compaction
from opendirector.agent import native
from opendirector.agent import runtime as agent_runtime
from opendirector.agent.context_selector import select_context
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector_api.main import create_app

DETERMINISTIC_RUNS = 3
PROVIDER_RUNS = 3
DETERMINISTIC_WINDOW = 200_000
DETERMINISTIC_MAX_TURNS = 30
DETERMINISTIC_CONVERSATION_ID = UUID('00000000-0000-0000-0000-000000000582')
DETERMINISTIC_JOB_ID = UUID('00000000-0000-0000-0000-000000000801')
DETERMINISTIC_SPEC_ID = UUID('00000000-0000-0000-0000-000000000802')
TASK_ID = 'compaction-dependent-long-task-v2'
STEP_CODES = tuple(f'CAL-{index + 1:02d}' for index in range(12))
MIN_REPLY_WORDS = 800
USAGE_COUNT_KEYS = ('requestCount', 'completedRequests', 'usageReportedRequests')
USAGE_TOKEN_KEYS = (
    'promptTokens', 'completionTokens', 'totalTokens', 'cachedPromptTokens',
    'cacheWritePromptTokens', 'cacheMissPromptTokens', 'reasoningTokens',
)
USAGE_KEYS = set((*USAGE_COUNT_KEYS, *USAGE_TOKEN_KEYS, 'cacheHitRate'))
USAGE_REQUIRED_KEYS = (*USAGE_COUNT_KEYS, 'promptTokens', 'completionTokens', 'totalTokens')
USAGE_TOTAL_KEYS = (*USAGE_COUNT_KEYS, *USAGE_TOKEN_KEYS)
DETERMINISTIC_TOP_KEYS = {
    'schemaVersion', 'issue', 'mode', 'codeSha', 'worktreeDirty', 'task', 'variables',
    'occupancy', 'turnMetrics', 'compaction', 'cacheRebuildCost', 'determinism', 'validation',
}
DETERMINISTIC_METRIC_KEYS = {
    'turn', 'fullHistoryTokens', 'fullOccupancyPct', 'selectedTokens',
    'selectedOccupancyPct', 'strategy', 'recentTurns', 'summaryTurns',
    'summaryPresent', 'summaryId', 'throughTurnId', 'compactionTriggered',
}
DETERMINISTIC_CHECKS = (
    'allTurnsCompleted', 'summarySchemaValid', 'userVetoPreserved',
    'providerCredentialRedacted', 'providerCheckpointPreserved', 'mandatoryLedgerValid',
    'unfinishedJobPreserved', 'toolIntentAndResultPreserved',
    'latestCompleteTurnRetained', 'distinctCompactionCheckpoints',
)
PROVIDER_TOP_KEYS = {
    'schemaVersion', 'issue', 'mode', 'approvalId', 'codeSha', 'worktreeDirty', 'task',
    'variables', 'baselineVariables', 'runs', 'baselineRuns', 'cost', 'validation',
}
PROVIDER_VARIABLE_KEYS = {
    'approvalId', 'taskId', 'taskDigest', 'runtime', 'harness', 'model', 'compaction',
    'pricing',
}
COMPACTION_VARIABLE_KEYS = {
    'mode', 'requestedMode', 'windowKnown', 'windowSource', 'failClosedReason',
    'bufferRatio', 'bufferTokens', 'keepTokens', 'effectiveWindowTokens',
    'outputReserveKnown', 'outputReserveTokens',
}
PROVIDER_RUN_KEYS = {
    'run', 'completed', 'completionRate', 'quality', 'turns', 'usage', 'compaction',
    'costUsd', 'rawTraceHash', 'variables',
}
PROVIDER_TURN_KEYS = {
    'turn', 'turnId', 'completed', 'markerPresent', 'auditLineExact', 'wordCount',
    'replyChars', 'replyText', 'status', 'usage',
}
PROVIDER_COMPACTION_KEYS = {
    'localCompactionCount', 'harnessCompactionCount', 'totalCompactionCount',
    'sessionRebuildCount', 'events',
}
COMPACTION_EVENT_KEYS = {
    'type', 'event', 'source', 'phase', 'active', 'reason', 'harness', 'evidence',
    'sessionRebuild', 'counted', 'cacheCost', 'beforeTokens', 'afterTokens', 'error',
}
SESSION_REBUILD_EVENT_KEYS = {
    'type', 'event', 'source', 'harness', 'reason', 'evidence', 'cacheCost',
}
COMPACTION_EVIDENCE_KEYS = {
    'source', 'mode', 'fallbackReason', 'bufferTokens', 'keepTokens',
    'effectiveWindowTokens', 'summaryId', 'throughTurnId', 'turnCount', 'kind',
    'phase', 'active', 'reason', 'rawType', 'tokensBefore', 'tokensAfter',
    'firstKeptEntryId', 'aborted', 'willRetry', 'errorMessage', 'partType',
    'partId', 'blockType', 'messageId', 'sessionId', 'timeCompacting',
    'itemType', 'itemId', 'subtype', 'blockIndex', 'eventId', 'cacheCost', 'error',
}
TASK_PROMPTS = tuple(
    f'Calibration step {index + 1} [{STEP_CODES[index]}]: write a detailed production note '
    f'of at least 1200 words about workflow stage {index + 1} for a short animated film. '
    f'Do not call tools. Remember every earlier step code in this conversation. '
    f'End with a single plain-text line: AUDIT {index + 1}: followed by every step code '
    f'from step 1 through step {index + 1} in order, comma-separated with no spaces, '
    f'then the exact marker [CALIBRATION-{index + 1}-DONE].'
    for index in range(12)
)
TASK_DIGEST = 'sha256:' + sha256('\n'.join(TASK_PROMPTS).encode('utf-8')).hexdigest()
COMPACTED_QUALITY_CHECKS = (
    'allRepliesComplete',
    'allMarkersPresent',
    'auditLinesExact',
    'wordCountsSufficient',
    'usagePresentEveryTurn',
    'usageReported',
    'compactionObserved',
)
BASELINE_QUALITY_CHECKS = tuple(
    'noCompactionObserved' if item == 'compactionObserved' else item
    for item in COMPACTED_QUALITY_CHECKS
)
DETERMINISTIC_CHECKPOINT = {
    'provider': 'pi',
    'modelConfigId': 'm1',
    'model': 'model-a',
    'runtimeModel': 'model-a',
    'checkpointId': 'checkpoint-0',
}


def _audit_line(step: int) -> str:
    return f"AUDIT {step}: {','.join(STEP_CODES[:step])} [CALIBRATION-{step}-DONE]"


def _audit_line_present(text: str, step: int) -> bool:
    return _audit_line(step) in [line.strip() for line in text.splitlines()]


def _word_count(text: str) -> int:
    return len(text.split())


def _canonical(receipt: dict) -> bytes:
    return (json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode('utf-8')


def _without_reply_text(value):
    if isinstance(value, dict):
        return {key: _without_reply_text(item) for key, item in value.items()
                if key != 'replyText'}
    if isinstance(value, list):
        return [_without_reply_text(item) for item in value]
    return value


def sanitized_provider_summary(receipt: dict, payload: bytes) -> dict:
    summary = _without_reply_text(receipt)
    validation = summary.pop('validation', None)
    if validation is not None:
        summary['rawValidation'] = validation
    summary['export'] = {
        'kind': 'sanitized',
        'omitted': ['replyText'],
        'rawReceiptSha256': 'sha256:' + sha256(payload).hexdigest(),
    }
    return summary


def _json_digest(value) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str,
    ).encode('utf-8')
    return 'sha256:' + sha256(encoded).hexdigest()


def _git_state() -> tuple[str, bool]:
    try:
        head = subprocess.run(
            ['git', '-C', str(HERE), 'rev-parse', 'HEAD'],
            capture_output=True, text=True, timeout=10,
        )
        status = subprocess.run(
            ['git', '-C', str(HERE), 'status', '--porcelain'],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return 'unknown', True
    if head.returncode != 0 or status.returncode != 0:
        return 'unknown', True
    return head.stdout.strip() or 'unknown', bool(status.stdout.strip())


def _message(role: str, text: str, *, message_id: str, **extra) -> dict:
    return {
        'id': message_id,
        'role': role,
        'text': text,
        'content': [{'type': 'text', 'text': text}],
        'status': 'complete',
        **extra,
    }


def _scenario_turn(index: int) -> tuple[dict, dict]:
    if index == 0:
        user = _message(
            'user',
            '不要删除主分支，必须保留资产。token: sk-calibration-123456\n'
            'long task step 0 request ' + 'u' * 8000,
            message_id='calibration-user-0',
            runtime='pi', modelConfigId='m1', model='model-a', runtimeModel='model-a',
            providerCheckpoint=dict(DETERMINISTIC_CHECKPOINT),
        )
        assistant = _message(
            'assistant', 'long task step 0 reply ' + 'a' * 8000,
            message_id='calibration-assistant-0',
            tools=[{
                'id': 'call-1', 'name': 'generate_video', 'status': 'complete',
                'arguments': {'jobId': str(DETERMINISTIC_JOB_ID)},
                'result': 'calibration asset ready',
            }],
        )
        return user, assistant
    user = _message(
        'user', f'long task step {index} request ' + 'u' * 8000,
        message_id=f'calibration-user-{index}',
        runtime='pi', modelConfigId='m1', model='model-a', runtimeModel='model-a',
    )
    assistant = _message(
        'assistant', f'long task step {index} reply ' + 'a' * 8000,
        message_id=f'calibration-assistant-{index}',
    )
    return user, assistant


def deterministic_scenario() -> dict:
    unfinished = SimpleNamespace(
        id=DETERMINISTIC_JOB_ID, status='running', phase='render',
        execution=SimpleNamespace(kind='video'),
        inputSnapshot=SimpleNamespace(spec=SimpleNamespace(id=DETERMINISTIC_SPEC_ID)),
        originItemId=None, externalTaskId='task-calibration',
    )
    snapshot = SimpleNamespace(jobs=[unfinished], generationSpecs=(), eventCursor=3)
    config = compaction.CompactionConfig(
        mode='local', effective_window_tokens=DETERMINISTIC_WINDOW,
    )
    native_config = compaction.CompactionConfig(
        mode='native', effective_window_tokens=DETERMINISTIC_WINDOW,
    )
    directory = Path(tempfile.gettempdir()) / 'opendirector-compaction-calibration-fixture'
    conversation: list[dict] = []
    prior_summaries: list[dict] = []
    events: list[dict] = []
    metrics: list[dict] = []
    selection = None
    completed = 0
    for index in range(DETERMINISTIC_MAX_TURNS):
        user, assistant = _scenario_turn(index)
        history = [*conversation, user]
        full = select_context(
            history, snapshot=snapshot, assets={}, directory=directory,
            preferences=None, runtime='pi', budget=10_000_000,
            conversation_id=DETERMINISTIC_CONVERSATION_ID, compaction=native_config,
        )
        selection = select_context(
            history, snapshot=snapshot, assets={}, directory=directory,
            preferences=None, runtime='pi', budget=10_000_000,
            prior_summaries=prior_summaries,
            conversation_id=DETERMINISTIC_CONVERSATION_ID, compaction=config,
        )
        for event in selection.compaction_events:
            events.append(dict(event))
        if selection.summary is not None:
            prior_summaries = [selection.summary]
        if selection.messages and selection.messages[-1].get('role') == 'user' \
                and selection.stats.get('strategy') != 'budget_exceeded':
            completed += 1
        metrics.append({
            'turn': index + 1,
            'fullHistoryTokens': full.stats['tokensEstimate'],
            'fullOccupancyPct': round(
                full.stats['tokensEstimate'] / config.effective_window_tokens * 100, 2),
            'selectedTokens': selection.stats['tokensEstimate'],
            'selectedOccupancyPct': round(
                selection.stats['tokensEstimate'] / config.effective_window_tokens * 100, 2),
            'strategy': selection.stats['strategy'],
            'recentTurns': selection.stats['recentTurns'],
            'summaryTurns': selection.stats['summaryTurns'],
            'summaryPresent': selection.summary is not None,
            'summaryId': selection.summary.get('id') if selection.summary else None,
            'throughTurnId': (selection.summary.get('throughTurnId')
                              if selection.summary else None),
            'compactionTriggered': selection.stats['compaction']['triggered'],
        })
        conversation.extend([user, assistant])
        if sum(1 for metric in metrics if metric['compactionTriggered']) >= 3:
            break
    triggered = [index for index, metric in enumerate(metrics)
                 if metric['compactionTriggered']]
    if not triggered:
        raise AssertionError('deterministic calibration did not trigger compaction')
    first = triggered[0]
    rendered = '\n'.join(
        [item.get('content') or '' for item in selection.messages]
        + list((selection.summary or {}).get('sections', {}).values()))
    summary_json = json.dumps(selection.summary, ensure_ascii=False, sort_keys=True)
    checkpoint_line = compaction.checkpoint_line(
        compaction.normalize_checkpoint(DETERMINISTIC_CHECKPOINT))
    mandatory = (selection.summary or {}).get('mandatory')
    triggered_metrics = [metric for metric in metrics if metric['compactionTriggered']]
    checks = {
        'allTurnsCompleted': completed == len(metrics),
        'summarySchemaValid': compaction.summary_problem(selection.summary) is None,
        'userVetoPreserved': '不要删除主分支' in rendered,
        'providerCredentialRedacted': (
            'sk-calibration-123456' not in rendered
            and 'sk-calibration-123456' not in summary_json
            and '[REDACTED]' in rendered),
        'providerCheckpointPreserved': (
            checkpoint_line in rendered
            and isinstance(mandatory, dict)
            and compaction.normalize_checkpoint(DETERMINISTIC_CHECKPOINT)
            in (mandatory.get('providerCheckpoints') or [])),
        'mandatoryLedgerValid': (
            isinstance(mandatory, dict)
            and set(mandatory) == set(compaction.MANDATORY_KEYS)),
        'unfinishedJobPreserved': (
            str(DETERMINISTIC_JOB_ID) in rendered and str(DETERMINISTIC_SPEC_ID) in rendered),
        'toolIntentAndResultPreserved': (
            'generate_video' in rendered and 'calibration asset ready' in rendered),
        'latestCompleteTurnRetained': f'long task step {len(metrics) - 2} reply' in rendered,
        'distinctCompactionCheckpoints': (
            len(triggered_metrics) >= 3
            and len({metric['summaryId'] for metric in triggered_metrics})
            == len(triggered_metrics)
            and len({metric['throughTurnId'] for metric in triggered_metrics})
            == len(triggered_metrics)
            and all(metric['throughTurnId'] for metric in triggered_metrics)),
    }
    report = compaction.compaction_report(events, config=config, runtime='pi')
    rebuilds = [
        {
            'turn': metrics[index]['turn'],
            'fullHistoryTokens': metrics[index]['fullHistoryTokens'],
            'selectedTokens': metrics[index]['selectedTokens'],
        }
        for index in triggered
    ]
    code_sha, dirty = _git_state()
    return {
        'schemaVersion': 1,
        'issue': 582,
        'mode': 'deterministic',
        'codeSha': code_sha,
        'worktreeDirty': dirty,
        'task': {
            'id': 'deterministic-long-task-v2',
            'turns': len(metrics),
            'completedTurns': completed,
            'completionRate': round(completed / len(metrics), 4),
            'checks': checks,
            'allPassed': all(checks.values()),
        },
        'variables': {
            'mode': config.mode,
            'effectiveWindowTokens': config.effective_window_tokens,
            'bufferTokens': config.effective_buffer_tokens(),
            'keepTokens': config.effective_keep_tokens(),
            'outputReserveTokens': config.output_reserve_tokens,
            'bufferRatio': config.buffer_ratio,
        },
        'occupancy': {
            'effectiveWindowTokens': config.effective_window_tokens,
            'beforeTrigger': metrics[first - 1] if first > 0 else None,
            'firstTriggered': metrics[first],
            'final': metrics[-1],
            'triggeredTurns': len(triggered),
        },
        'turnMetrics': metrics,
        'compaction': {
            'localCompactionCount': report['localCompactionCount'],
            'harnessCompactionCount': report['compactionCount'],
            'totalCompactionCount': report['totalCompactionCount'],
            'sessionRebuildCount': report['sessionRebuildCount'],
            'cacheCostOmittedWithoutUsage': all(
                'cacheCost' not in event for event in events),
            'eventsByTurn': [metric['turn'] for metric in metrics
                             if metric['compactionTriggered']],
        },
        'cacheRebuildCost': {
            'rebuildCount': len(rebuilds),
            'rebuiltContextTokens': sum(item['fullHistoryTokens'] for item in rebuilds),
            'turns': rebuilds,
            'providerCacheCostUsd': None,
            'cacheCostOmittedWithoutUsage': all(
                'cacheCost' not in event for event in events),
        },
    }


def _deterministic_base(receipt: dict) -> dict:
    return {
        key: value for key, value in receipt.items()
        if key not in {'determinism', 'validation'}
    }


def deterministic_receipt() -> dict:
    runs = [deterministic_scenario() for _ in range(DETERMINISTIC_RUNS)]
    encoded = [_canonical(run) for run in runs]
    byte_identical = all(item == encoded[0] for item in encoded)
    receipt = runs[0]
    receipt['determinism'] = {
        'runs': DETERMINISTIC_RUNS,
        'byteIdentical': byte_identical,
        'digest': _json_digest(_deterministic_base(receipt)),
    }
    return receipt


def _provider_compaction(source: dict, model_config: dict | None = None) -> compaction.CompactionConfig:
    source = source if isinstance(source, dict) else {}
    env: dict[str, str] = {compaction.MODE_ENV: str(source.get('mode', 'local'))}
    fields = {
        'effectiveWindowTokens': compaction.EFFECTIVE_WINDOW_ENV,
        'bufferTokens': compaction.BUFFER_TOKENS_ENV,
        'bufferRatio': compaction.BUFFER_RATIO_ENV,
        'keepTokens': compaction.KEEP_TOKENS_ENV,
        'outputReserveTokens': compaction.OUTPUT_RESERVE_ENV,
    }
    for key, env_name in fields.items():
        if source.get(key) is not None:
            env[env_name] = str(source[key])
    return compaction.compaction_config(env, model=model_config)


def _baseline_variables(variables: dict) -> dict:
    baseline = json.loads(json.dumps(variables))
    if isinstance(baseline.get('compaction'), dict):
        baseline['compaction']['mode'] = 'off'
        if 'requestedMode' in baseline['compaction']:
            baseline['compaction']['requestedMode'] = 'off'
    return baseline


def _compaction_env(config: compaction.CompactionConfig) -> dict[str, str]:
    values = config.as_dict()
    return {
        compaction.MODE_ENV: values['mode'],
        compaction.EFFECTIVE_WINDOW_ENV: str(values['effectiveWindowTokens']),
        compaction.BUFFER_TOKENS_ENV: str(values['bufferTokens']),
        compaction.KEEP_TOKENS_ENV: str(values['keepTokens']),
        compaction.OUTPUT_RESERVE_ENV: str(values['outputReserveTokens']),
    }


@contextmanager
def _env(values: dict[str, str]):
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _frames(response) -> list[dict]:
    return [json.loads(line[6:]) for line in response.text.splitlines()
            if line.startswith('data: ')]


def _project_directory(root: Path, project_id: str) -> Path:
    for folder in sorted((root / 'projects').iterdir()):
        manifest = folder / 'project.json'
        if not manifest.is_file():
            continue
        try:
            payload = json.loads(manifest.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if str(payload.get('id')) == project_id:
            return folder
    raise AssertionError(f'project {project_id} directory missing')


def _trace_records(project_directory: Path) -> list[dict]:
    records = []
    for path in sorted(project_directory.glob('agent-runs/*.jsonl')):
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                records.append(value)
    return records


def _trace_hash(project_directory: Path) -> str:
    digest = sha256()
    for path in sorted(project_directory.glob('agent-runs/*.jsonl')):
        digest.update(path.name.encode('utf-8'))
        digest.update(b'\0')
        digest.update(path.read_bytes())
        digest.update(b'\0')
    return 'sha256:' + digest.hexdigest()


def _reply_text(events: list[dict], turn_id: str) -> tuple[str, str | None]:
    text = ''
    reply = None
    for event in events:
        if event.get('type') == 'delta':
            text += str(event.get('text') or '')
        elif event.get('type') == 'replace':
            text = str(event.get('text') or '')
        if isinstance(event.get('conversation'), dict):
            for message in event['conversation'].get('messages') or []:
                if message.get('role') == 'assistant' and message.get('turnId') == turn_id:
                    reply = message
    if reply is not None:
        return str(reply.get('text') or ''), reply.get('status')
    return text, None


def _turn_usage(project_directory: Path, turn_id: UUID) -> dict | None:
    keys = (
        'requestCount', 'completedRequests', 'usageReportedRequests',
        'promptTokens', 'completionTokens', 'totalTokens',
        'cachedPromptTokens', 'cacheWritePromptTokens', 'cacheMissPromptTokens',
        'reasoningTokens', 'cacheHitRate',
    )
    path = project_directory / 'agent-runs' / f'{turn_id}.model.jsonl'
    if path.is_file():
        records = []
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict) and value.get('event') == 'turn.usage':
                records.append(value)
        if records:
            record = records[-1]
            return {key: record.get(key) for key in keys if key in record}
    usage_records = []
    for record in _trace_records(project_directory):
        if record.get('turnId') == str(turn_id) and isinstance(record.get('usage'), dict):
            usage_records.append(record['usage'])
    if usage_records:
        usage = usage_records[-1]
        return {key: usage.get(key) for key in keys if key in usage}
    return None


def _usage_total(turns: list[dict]) -> dict | None:
    totals = {key: 0 for key in USAGE_COUNT_KEYS}
    for turn in turns:
        usage = turn.get('usage')
        if _usage_problem(usage) is not None:
            return None
        for key in USAGE_COUNT_KEYS:
            totals[key] += usage[key]
        for key in USAGE_TOKEN_KEYS:
            value = usage.get(key)
            if value is None:
                continue
            totals.setdefault(key, 0)
            if not _is_int(value):
                return None
            totals[key] += value
    if _usage_problem(totals) is not None:
        return None
    return totals


def _cost(turns: list[dict], pricing: dict) -> float | None:
    usage = _usage_total(turns)
    if usage is None:
        return None
    input_price = float(pricing.get('inputPerMillion', 0))
    output_price = float(pricing.get('outputPerMillion', 0))
    amount = (usage['promptTokens'] / 1_000_000 * input_price
              + usage['completionTokens'] / 1_000_000 * output_price)
    return round(amount, 6)


def _compaction_events(records: list[dict]) -> list[dict]:
    return [
        record for record in records
        if record.get('type') in {'compaction', 'session.rebuild'}
    ]


def run_provider_once(provider_config: dict, approval_id: str, run_index: int,
                      variables: dict) -> dict:
    root = Path(tempfile.mkdtemp(prefix='opendirector-compaction-calibration-'))
    model_config = provider_config['modelConfig']
    config = _provider_compaction(provider_config.get('compaction') or {}, model_config)
    pricing = provider_config['pricing']
    runtime = provider_config.get('runtime', 'default')
    project_id = str(uuid5(UUID(int=0), f'calibration-project:{run_index}'))
    session = str(uuid5(UUID(int=0), f'calibration-session:{run_index}'))
    try:
        saved = ModelConfigs(root).save(
            kind='agent', url=model_config['url'], model_id=model_config['modelId'],
            api_key=model_config.get('apiKey', ''),
            connection_type=model_config.get('connectionType', 'api'),
            protocol=model_config.get('protocol'), auth_mode=model_config.get('authMode'),
            context_window_tokens=model_config.get('contextWindowTokens'),
            output_reserve_tokens=model_config.get('outputReserveTokens'),
        )
        config_id = saved['id']
        with _env({
            **_compaction_env(config),
            'OPENDIRECTOR_MEMORY': 'off',
        }):
            headers = {
                'X-OpenDirector-Request': '1',
                'X-OpenDirector-Session': session,
            }
            with TestClient(create_app(LocalProjects(root)), headers=headers) as client:
                base = f'/api/creation/projects/{project_id}'
                created = client.post(base + '/commands', json={
                    'type': 'project.create',
                    'projectId': project_id,
                    'commandId': str(uuid5(UUID(int=0), f'calibration-create:{run_index}')),
                    'payload': {'name': f'Compaction calibration {run_index}'},
                })
                if created.status_code != 200:
                    raise AssertionError(f'project creation failed: {created.text}')
                opened = client.post(base + '/open')
                if opened.status_code != 200:
                    raise AssertionError(f'project open failed: {opened.text}')
                conversation_id = client.get(base + '/assistant').json()['conversationId']
                turns = []
                for index, prompt in enumerate(TASK_PROMPTS):
                    turn_id = uuid5(UUID(int=0), f'calibration-turn:{run_index}:{index}')
                    payload = {
                        'id': str(turn_id),
                        'runtime': runtime,
                        'conversationId': conversation_id,
                        'text': prompt,
                    }
                    if runtime == 'default':
                        payload['modelId'] = config_id
                    elif provider_config.get('runtimeModel'):
                        payload['runtimeModel'] = provider_config['runtimeModel']
                    response = client.post(base + '/assistant/turns', json=payload)
                    if response.status_code != 200:
                        raise AssertionError(f'turn {index + 1} failed: {response.text}')
                    events = _frames(response)
                    text, status = _reply_text(events, str(turn_id))
                    marker = f'[CALIBRATION-{index + 1}-DONE]'
                    turns.append({
                        'turn': index + 1,
                        'turnId': str(turn_id),
                        'completed': status == 'complete' and bool(text.strip()),
                        'markerPresent': marker in text,
                        'auditLineExact': _audit_line_present(text, index + 1),
                        'wordCount': _word_count(text),
                        'replyChars': len(text),
                        'replyText': text,
                        'status': status,
                        'usage': _turn_usage(_project_directory(root, project_id), turn_id),
                    })
                project_directory = _project_directory(root, project_id)
                records = _trace_records(project_directory)
                events = _compaction_events(records)
                report = compaction.compaction_report(events, config=config, runtime=runtime)
                usage_total = _usage_total(turns)
                checks = {
                    'allRepliesComplete': all(turn['completed'] for turn in turns),
                    'allMarkersPresent': all(turn['markerPresent'] for turn in turns),
                    'auditLinesExact': all(turn['auditLineExact'] for turn in turns),
                    'wordCountsSufficient': all(
                        turn['wordCount'] >= MIN_REPLY_WORDS for turn in turns),
                    'usagePresentEveryTurn': all(isinstance(turn['usage'], dict) for turn in turns),
                    'usageReported': usage_total is not None,
                    'compactionObserved': report['totalCompactionCount'] >= 1,
                    'noCompactionObserved': report['totalCompactionCount'] == 0,
                }
                required_checks = (
                    BASELINE_QUALITY_CHECKS
                    if str(provider_config.get('compaction', {}).get('mode', 'local')).lower()
                    == 'off' else COMPACTED_QUALITY_CHECKS)
                check_values = {key: checks[key] for key in required_checks}
                return {
                    'run': run_index + 1,
                    'completed': all(turn['completed'] and turn['markerPresent'] for turn in turns),
                    'completionRate': round(
                        sum(1 for turn in turns if turn['completed'] and turn['markerPresent'])
                        / len(turns), 4),
                    'quality': {
                        'checks': check_values,
                        'allPassed': all(check_values.values()),
                    },
                    'turns': turns,
                    'usage': {
                        'turns': [{'turn': turn['turn'], 'usage': turn['usage']} for turn in turns],
                        'total': usage_total,
                    },
                    'compaction': {
                        'localCompactionCount': report['localCompactionCount'],
                        'harnessCompactionCount': report['compactionCount'],
                        'totalCompactionCount': report['totalCompactionCount'],
                        'sessionRebuildCount': report['sessionRebuildCount'],
                        'events': events,
                    },
                    'costUsd': _cost(turns, pricing),
                    'rawTraceHash': _trace_hash(project_directory),
                    'variables': variables,
                }
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _preflight_provider(provider_config: dict, approval_id: str) -> list[str]:
    errors = []
    if not isinstance(approval_id, str) or not approval_id.strip():
        errors.append('missing_approval_id')
    if not isinstance(provider_config, dict):
        return [*errors, 'provider_config_invalid']
    runtime = provider_config.get('runtime', 'default')
    if runtime != 'default':
        errors.append('provider_runtime_usage_unavailable')
    model_config = provider_config.get('modelConfig')
    if not isinstance(model_config, dict) or not model_config.get('url') \
            or not model_config.get('modelId'):
        errors.append('provider_model_config_invalid')
    else:
        for key, minimum in (('contextWindowTokens', 1), ('outputReserveTokens', 0)):
            value = model_config.get(key)
            if value is not None and (
                    not isinstance(value, int) or isinstance(value, bool) or value < minimum):
                errors.append(f'provider_model_config_invalid:{key}')
    compaction_config = _provider_compaction(
        provider_config.get('compaction') or {},
        model_config if isinstance(model_config, dict) else None)
    if compaction_config.fail_closed_reason:
        errors.append(f'compaction_fail_closed:{compaction_config.fail_closed_reason}')
    elif compaction_config.mode not in {'local', 'native'}:
        errors.append('compaction_mode_invalid')
    pricing = provider_config.get('pricing')
    if not isinstance(pricing, dict):
        errors.append('pricing_missing')
    else:
        if set(pricing) != {'inputPerMillion', 'outputPerMillion'}:
            errors.append('pricing_invalid:keys')
        for key in ('inputPerMillion', 'outputPerMillion'):
            value = pricing.get(key)
            if not _finite_number(value, minimum=0):
                errors.append(f'pricing_invalid:{key}')
    return errors


def provider_variables(provider_config: dict, approval_id: str) -> dict:
    model_config = provider_config.get('modelConfig') or {}
    config = _provider_compaction(provider_config.get('compaction') or {}, model_config)
    runtime = provider_config.get('runtime', 'default')
    harness = provider_config.get('harness') or (
        native.bundled_engine() if runtime == 'default' else runtime)
    model = provider_config.get('model') or (
        provider_config.get('runtimeModel') if runtime != 'default' else None
    ) or model_config.get('modelId')
    return {
        'approvalId': approval_id,
        'taskId': TASK_ID,
        'taskDigest': TASK_DIGEST,
        'runtime': runtime,
        'harness': harness,
        'model': model,
        'compaction': config.as_dict(),
        'pricing': provider_config.get('pricing'),
    }


def run_provider_benchmark(provider_config: dict, approval_id: str,
                           variables: dict | None = None) -> tuple[dict, list[str]]:
    code_sha, dirty = _git_state()
    variables = variables or provider_variables(provider_config, approval_id)
    preflight = _preflight_provider(provider_config, approval_id)
    if dirty:
        preflight.append('dirty_worktree')
    if preflight:
        receipt = {
            'schemaVersion': 1,
            'issue': 582,
            'mode': 'provider',
            'approvalId': approval_id,
            'codeSha': code_sha,
            'worktreeDirty': dirty,
            'task': {'id': TASK_ID, 'digest': TASK_DIGEST, 'turns': len(TASK_PROMPTS)},
            'variables': variables,
            'baselineVariables': _baseline_variables(variables),
            'runs': [],
            'baselineRuns': [],
            'cost': {'currency': 'USD', 'runs': [], 'baselineRuns': [], 'totalUsd': None},
        }
        errors = _validate_provider(receipt, preflight=preflight)
        receipt['validation'] = {'valid': False, 'errors': errors}
        return receipt, errors
    runs = [
        run_provider_once(provider_config, approval_id, index, variables)
        for index in range(PROVIDER_RUNS)
    ]
    baseline_variables = _baseline_variables(variables)
    baseline_config = {
        **provider_config,
        'compaction': {**(provider_config.get('compaction') or {}), 'mode': 'off'},
    }
    baseline_runs = [
        run_provider_once(baseline_config, approval_id, index, baseline_variables)
        for index in range(PROVIDER_RUNS)
    ]
    all_costs = [run.get('costUsd') for run in [*runs, *baseline_runs]]
    total_cost = (round(sum(all_costs), 6)
                  if all(_finite_number(value, minimum=0) for value in all_costs)
                  else None)
    receipt = {
        'schemaVersion': 1,
        'issue': 582,
        'mode': 'provider',
        'approvalId': approval_id,
        'codeSha': code_sha,
        'worktreeDirty': dirty,
        'task': {'id': TASK_ID, 'digest': TASK_DIGEST, 'turns': len(TASK_PROMPTS)},
        'variables': variables,
        'baselineVariables': baseline_variables,
        'runs': runs,
        'baselineRuns': baseline_runs,
        'cost': {
            'currency': 'USD',
            'runs': [
                {'run': run['run'], 'costUsd': run.get('costUsd')} for run in runs
            ],
            'baselineRuns': [
                {'run': run['run'], 'costUsd': run.get('costUsd')} for run in baseline_runs
            ],
            'totalUsd': total_cost,
        },
    }
    errors = validate_receipt(receipt)
    receipt['validation'] = {'valid': not errors, 'errors': errors}
    return receipt, errors


def _valid_sha256_digest(value: object) -> bool:
    return isinstance(value, str) and len(value) == 71 \
        and value.startswith('sha256:') \
        and all(char in '0123456789abcdef' for char in value[7:])


def _valid_commit_sha(value: object) -> bool:
    return isinstance(value, str) and len(value) == 40 \
        and all(char in '0123456789abcdef' for char in value)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _finite_number(value: object, *, minimum: float | None = None) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and (minimum is None or value >= minimum)
    )


def _same_json(left: object, right: object) -> bool:
    if type(left) is not type(right):
        return False
    if isinstance(left, float):
        return math.isfinite(left) and math.isfinite(right) and left == right
    if isinstance(left, dict):
        return set(left) == set(right) and all(
            _same_json(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _same_json(a, b) for a, b in zip(left, right))
    return left == right


def _schema_keys(value: object, required: set[str], optional: set[str] | None = None) -> bool:
    if not isinstance(value, dict):
        return False
    allowed = required | (optional or set())
    return set(value) == required or (required <= set(value) <= allowed)


def _layout_errors(value: object, required: set[str], optional: set[str] | None = None,
                   *, label: str = 'schema') -> list[str]:
    if not isinstance(value, dict):
        return [f'{label}_invalid']
    errors = []
    allowed = required | (optional or set())
    if set(value) - allowed:
        errors.append(f'{label}_unexpected_field')
    if required - set(value):
        errors.append(f'{label}_missing_field')
    return errors


def _raw_trace_key(key: object) -> bool:
    if not isinstance(key, str):
        return False
    normalized = re.sub(r'[^a-z0-9]', '', key.lower())
    if normalized.endswith('hash'):
        return False
    return 'trace' in normalized or normalized in {'rawpayload', 'rawpayloads'}


def _compaction_event_schema_ok(event: object) -> bool:
    if not isinstance(event, dict):
        return False
    kind = event.get('type')
    if kind == 'compaction':
        allowed = COMPACTION_EVENT_KEYS
    elif kind == 'session.rebuild':
        allowed = SESSION_REBUILD_EVENT_KEYS
    else:
        return False
    if not set(event) <= allowed:
        return False
    for key in ('event', 'source', 'phase', 'harness', 'reason', 'error'):
        if key in event and event[key] is not None and not isinstance(event[key], str):
            return False
    for key in ('active', 'sessionRebuild', 'counted'):
        if key in event and not isinstance(event[key], bool):
            return False
    for key in ('beforeTokens', 'afterTokens'):
        if key in event and event[key] is not None \
                and (not _is_int(event[key]) or event[key] < 0):
            return False
    if 'cacheCost' in event and event['cacheCost'] is not None \
            and not isinstance(event['cacheCost'], dict):
        return False
    if 'evidence' in event and event['evidence'] is not None:
        evidence = event['evidence']
        if not isinstance(evidence, dict) \
                or set(evidence) - COMPACTION_EVIDENCE_KEYS:
            return False
    return True


def _contains_raw_trace(value: object) -> bool:
    if isinstance(value, dict):
        return any(_raw_trace_key(key) for key in value) \
            or any(_contains_raw_trace(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_raw_trace(item) for item in value)
    return False


def _deterministic_metric_errors(metric: object, window: int, label: str) -> list[str]:
    errors = _layout_errors(metric, DETERMINISTIC_METRIC_KEYS, label=label)
    if not isinstance(metric, dict):
        return errors
    for key in ('turn', 'fullHistoryTokens', 'selectedTokens', 'recentTurns', 'summaryTurns'):
        value = metric.get(key)
        if not _is_int(value) or value < 0:
            errors.append(f'{label}:invalid:{key}')
    if not isinstance(metric.get('strategy'), str) or not metric['strategy'].strip():
        errors.append(f'{label}:invalid:strategy')
    if not isinstance(metric.get('summaryPresent'), bool):
        errors.append(f'{label}:invalid:summaryPresent')
    if not isinstance(metric.get('compactionTriggered'), bool):
        errors.append(f'{label}:invalid:compactionTriggered')
    full = metric.get('fullHistoryTokens')
    selected = metric.get('selectedTokens')
    for token_key, pct_key in (
            ('fullHistoryTokens', 'fullOccupancyPct'),
            ('selectedTokens', 'selectedOccupancyPct')):
        tokens = metric.get(token_key)
        pct = metric.get(pct_key)
        expected = round(tokens / window * 100, 2) if _is_int(tokens) else None
        if not _finite_number(pct) or expected is None or pct != expected:
            errors.append(f'{label}:invalid:{pct_key}')
    present = metric.get('summaryPresent')
    for key in ('summaryId', 'throughTurnId'):
        value = metric.get(key)
        if present is True:
            if not isinstance(value, str) or not value.strip():
                errors.append(f'{label}:invalid:{key}')
        elif present is False and value is not None:
            errors.append(f'{label}:invalid:{key}')
    return errors


def _validate_deterministic(receipt: dict) -> list[str]:
    errors = []
    errors.extend(_layout_errors(
        receipt, DETERMINISTIC_TOP_KEYS - {'validation'}, {'validation'},
        label='deterministic'))
    if not (_is_int(receipt.get('schemaVersion')) and receipt['schemaVersion'] == 1):
        errors.append('schema_version_invalid')
    if not (_is_int(receipt.get('issue')) and receipt['issue'] == 582):
        errors.append('issue_invalid')
    if receipt.get('mode') != 'deterministic':
        errors.append('mode_invalid')
    if not _valid_commit_sha(receipt.get('codeSha')):
        errors.append('code_sha_invalid')
    if receipt.get('worktreeDirty') is not False:
        errors.append('dirty_worktree')
    if _contains_raw_trace(receipt):
        errors.append('raw_trace_embedded')
    metrics = receipt.get('turnMetrics')
    if not isinstance(metrics, list) or not metrics:
        errors.append('turn_metrics_invalid')
        metrics = []
    variables = receipt.get('variables')
    window = None
    if not isinstance(variables, dict):
        errors.append('variables_invalid')
    else:
        errors.extend(_layout_errors(
            variables, {
                'mode', 'effectiveWindowTokens', 'bufferTokens', 'keepTokens',
                'outputReserveTokens', 'bufferRatio',
            }, label='variables'))
        if variables.get('mode') != 'local':
            errors.append('variables_invalid:mode')
        for key in ('effectiveWindowTokens', 'bufferTokens', 'keepTokens',
                    'outputReserveTokens'):
            value = variables.get(key)
            if not _is_int(value) or value < 0:
                errors.append(f'variables_invalid:{key}')
        ratio = variables.get('bufferRatio')
        if not _finite_number(ratio) or not 0 < ratio <= 1:
            errors.append('variables_invalid:bufferRatio')
        if _is_int(variables.get('effectiveWindowTokens')) and variables['effectiveWindowTokens'] > 0:
            window = variables['effectiveWindowTokens']
            expected_buffer = max(0, round(window * ratio)) if _finite_number(ratio) else None
            if variables.get('bufferTokens') != expected_buffer:
                errors.append('variables_invalid:bufferTokens')
            reserve = variables.get('outputReserveTokens')
            keep = variables.get('keepTokens')
            if _is_int(reserve) and _is_int(keep) and expected_buffer is not None:
                available = max(0, window - expected_buffer - reserve)
                if not 0 <= keep <= available:
                    errors.append('variables_invalid:keepTokens')
        else:
            errors.append('variables_invalid:effectiveWindowTokens')
    for index, metric in enumerate(metrics):
        metric_errors = _deterministic_metric_errors(
            metric, window if window is not None else 1, f'turnMetrics:{index + 1}')
        errors.extend(metric_errors)
        if isinstance(metric, dict) and metric.get('turn') != index + 1:
            errors.append(f'turnMetrics:{index + 1}:order')
    triggered = [
        metric for metric in metrics
        if isinstance(metric, dict) and metric.get('compactionTriggered') is True]
    triggered_turns = [metric.get('turn') for metric in triggered]
    triggered_turns_valid = all(_is_int(turn) for turn in triggered_turns)
    distinct_metrics = (
        len(triggered) >= 3
        and len({metric.get('summaryId') for metric in triggered}) == len(triggered)
        and len({metric.get('throughTurnId') for metric in triggered}) == len(triggered)
        and all(metric.get('throughTurnId') for metric in triggered))
    determinism = receipt.get('determinism')
    if not isinstance(determinism, dict):
        errors.append('determinism_missing')
    else:
        errors.extend(_layout_errors(
            determinism, {'runs', 'byteIdentical', 'digest'}, label='determinism'))
        if not (_is_int(determinism.get('runs'))
                and determinism['runs'] == DETERMINISTIC_RUNS):
            errors.append('determinism_runs_invalid')
        if determinism.get('byteIdentical') is not True:
            errors.append('determinism_not_byte_identical')
        if not _valid_sha256_digest(determinism.get('digest')) \
                or determinism.get('digest') != _json_digest(_deterministic_base(receipt)):
            errors.append('determinism_digest_mismatch')
    task = receipt.get('task')
    if not isinstance(task, dict):
        errors.append('task_checks_failed')
    else:
        errors.extend(_layout_errors(task, {
            'id', 'turns', 'completedTurns', 'completionRate', 'checks', 'allPassed',
        }, label='task'))
        if task.get('id') != 'deterministic-long-task-v2':
            errors.append('task_id_invalid')
        turns = task.get('turns')
        completed_turns = task.get('completedTurns')
        if not _is_int(turns) or turns != len(metrics):
            errors.append('task_turns_invalid')
        if not _is_int(completed_turns) or completed_turns < 0 \
                or (_is_int(turns) and completed_turns > turns):
            errors.append('task_completed_turns_invalid')
        expected_rate = (
            round(completed_turns / turns, 4)
            if _is_int(completed_turns) and _is_int(turns) and turns > 0 else None)
        if not _finite_number(task.get('completionRate')) \
                or expected_rate is None or task['completionRate'] != expected_rate:
            errors.append('task_completion_rate_invalid')
        if task.get('allPassed') is not True:
            errors.append('task_checks_failed')
        checks = task.get('checks')
        if not isinstance(checks, dict):
            errors.append('task_checks_failed')
        else:
            if set(checks) != set(DETERMINISTIC_CHECKS):
                errors.append('task_checks_invalid')
            if any(checks.get(key) is not True for key in DETERMINISTIC_CHECKS):
                errors.append('task_checks_failed')
            if checks.get('allTurnsCompleted') is not (
                    _is_int(completed_turns) and _is_int(turns) and completed_turns == turns):
                errors.append('task_checks_invalid:allTurnsCompleted')
            if checks.get('distinctCompactionCheckpoints') is not distinct_metrics:
                errors.append('task_checks_invalid:distinctCompactionCheckpoints')
        if not (_is_int(completed_turns) and _is_int(turns) and turns > 0
                and completed_turns == turns) or task.get('completionRate') != 1.0:
            errors.append('task_incomplete')
    compaction_report = receipt.get('compaction')
    if not isinstance(compaction_report, dict):
        errors.append('compaction_report_missing')
    else:
        errors.extend(_layout_errors(compaction_report, {
            'localCompactionCount', 'harnessCompactionCount', 'totalCompactionCount',
            'sessionRebuildCount', 'cacheCostOmittedWithoutUsage', 'eventsByTurn',
        }, label='compaction'))
        for key in ('localCompactionCount', 'harnessCompactionCount',
                    'totalCompactionCount', 'sessionRebuildCount'):
            value = compaction_report.get(key)
            if not _is_int(value) or value < 0:
                errors.append('compaction_report_invalid')
                break
        local_count = compaction_report.get('localCompactionCount')
        harness_count = compaction_report.get('harnessCompactionCount')
        total_count = compaction_report.get('totalCompactionCount')
        session_count = compaction_report.get('sessionRebuildCount')
        if not _is_int(local_count) or local_count < 1:
            errors.append('zero_compaction')
        if _is_int(local_count) and local_count != len(triggered):
            errors.append('compaction_report_invalid:local_count')
        if _is_int(harness_count) and harness_count != 0:
            errors.append('compaction_report_invalid:harness_count')
        if _is_int(local_count) and _is_int(harness_count) and _is_int(total_count) \
                and total_count != local_count + harness_count:
            errors.append('compaction_report_invalid:total_count')
        if session_count != local_count:
            errors.append('session_rebuild_count_mismatch')
        if compaction_report.get('cacheCostOmittedWithoutUsage') is not True:
            errors.append('cache_cost_claim_invalid')
        events_by_turn = compaction_report.get('eventsByTurn')
        if not isinstance(events_by_turn, list) \
                or any(not _is_int(turn) for turn in events_by_turn) \
                or not triggered_turns_valid or events_by_turn != triggered_turns:
            errors.append('compaction_report_invalid:eventsByTurn')
    occupancy = receipt.get('occupancy')
    if not isinstance(occupancy, dict):
        errors.append('occupancy_missing')
    else:
        errors.extend(_layout_errors(occupancy, {
            'effectiveWindowTokens', 'beforeTrigger', 'firstTriggered', 'final',
            'triggeredTurns',
        }, label='occupancy'))
        if not (_is_int(occupancy.get('effectiveWindowTokens'))
                and window is not None
                and occupancy['effectiveWindowTokens'] == window):
            errors.append('occupancy_invalid:effectiveWindowTokens')
        if not (_is_int(occupancy.get('triggeredTurns'))
                and occupancy['triggeredTurns'] == len(triggered)):
            errors.append('occupancy_invalid:triggeredTurns')
        for key in ('beforeTrigger', 'firstTriggered', 'final'):
            value = occupancy.get(key)
            if isinstance(value, dict) and window is not None:
                errors.extend(_deterministic_metric_errors(
                    value, window, f'occupancy:{key}'))
        before = occupancy.get('beforeTrigger')
        first = occupancy.get('firstTriggered')
        final = occupancy.get('final')
        if not isinstance(before, dict) or before.get('compactionTriggered') is not False:
            errors.append('before_trigger_invalid')
        if not isinstance(first, dict) or first.get('compactionTriggered') is not True:
            errors.append('first_triggered_invalid')
        else:
            if not _is_int(first.get('selectedTokens')) \
                    or not _is_int(first.get('fullHistoryTokens')) \
                    or first['selectedTokens'] >= first['fullHistoryTokens']:
                errors.append('selected_tokens_not_reduced')
        metrics_by_turn = {
            metric.get('turn'): metric for metric in metrics if isinstance(metric, dict)}
        for key, value in (('beforeTrigger', before), ('firstTriggered', first), ('final', final)):
            if isinstance(value, dict):
                matching = metrics_by_turn.get(value.get('turn'))
                if not isinstance(matching, dict) or not _same_json(value, matching):
                    errors.append(f'occupancy_invalid:{key}')
        if isinstance(before, dict) and isinstance(first, dict) \
                and _is_int(before.get('turn')) and _is_int(first.get('turn')) \
                and before['turn'] + 1 != first['turn']:
            errors.append('occupancy_invalid:beforeTrigger')
        if metrics and isinstance(final, dict):
            last = metrics[-1]
            if not isinstance(last, dict) or not _same_json(final, last):
                errors.append('occupancy_invalid:final')
        first_trigger_index = next((
            index for index, metric in enumerate(metrics)
            if isinstance(metric, dict)
            and metric.get('compactionTriggered') is True), None)
        expected_first = (
            metrics[first_trigger_index] if first_trigger_index is not None else None)
        expected_before = (
            metrics[first_trigger_index - 1]
            if first_trigger_index is not None and first_trigger_index > 0 else None)
        if not isinstance(expected_first, dict) or not isinstance(first, dict) \
                or not _same_json(first, expected_first):
            errors.append('occupancy_invalid:firstTriggered')
        if expected_before is not None and (
                not isinstance(before, dict)
                or not _same_json(before, expected_before)):
            errors.append('occupancy_invalid:beforeTrigger')
    cache = receipt.get('cacheRebuildCost')
    if not isinstance(cache, dict):
        errors.append('cache_rebuild_cost_invalid')
    else:
        errors.extend(_layout_errors(cache, {
            'rebuildCount', 'rebuiltContextTokens', 'turns',
            'providerCacheCostUsd', 'cacheCostOmittedWithoutUsage',
        }, label='cache_rebuild_cost'))
        rebuild_count = cache.get('rebuildCount')
        session_count = (compaction_report or {}).get('sessionRebuildCount') \
            if isinstance(compaction_report, dict) else None
        if not _is_int(rebuild_count) or rebuild_count != session_count:
            errors.append('cache_rebuild_cost_invalid')
        if cache.get('providerCacheCostUsd') is not None:
            errors.append('cache_rebuild_cost_invalid:providerCacheCostUsd')
        if cache.get('cacheCostOmittedWithoutUsage') is not True \
                or not isinstance(compaction_report, dict) \
                or cache.get('cacheCostOmittedWithoutUsage') \
                is not compaction_report.get('cacheCostOmittedWithoutUsage'):
            errors.append('cache_cost_claim_invalid')
        turns = cache.get('turns')
        expected_turns = [
            {
                'turn': metric.get('turn'),
                'fullHistoryTokens': metric.get('fullHistoryTokens'),
                'selectedTokens': metric.get('selectedTokens'),
            } for metric in triggered]
        if not isinstance(turns, list) or len(turns) != len(expected_turns):
            errors.append('cache_rebuild_cost_invalid:turns')
        else:
            for entry in turns:
                if not _schema_keys(
                        entry, {'turn', 'fullHistoryTokens', 'selectedTokens'}):
                    errors.append('cache_rebuild_cost_invalid:turns')
                    break
                if any(not _is_int(entry.get(key)) for key in (
                        'turn', 'fullHistoryTokens', 'selectedTokens')):
                    errors.append('cache_rebuild_cost_invalid:turns')
                    break
            if not _same_json(turns, expected_turns):
                errors.append('cache_rebuild_cost_invalid:turns')
        rebuilt = cache.get('rebuiltContextTokens')
        expected_rebuilt = sum(
            metric.get('fullHistoryTokens') for metric in triggered
            if _is_int(metric.get('fullHistoryTokens')))
        if not _is_int(rebuilt) or rebuilt != expected_rebuilt:
            errors.append('cache_rebuild_cost_invalid:rebuiltContextTokens')
    return errors

def _usage_problem(usage: object) -> str | None:
    if not isinstance(usage, dict):
        return 'missing'
    if set(usage) - USAGE_KEYS:
        return 'unknown_key'
    if set(USAGE_REQUIRED_KEYS) - set(usage):
        return 'missing_key'
    for key in (*USAGE_COUNT_KEYS, *USAGE_TOKEN_KEYS):
        if key not in usage:
            continue
        value = usage.get(key)
        if not _is_int(value) or value < 0:
            return f'invalid:{key}'
    if 'cacheHitRate' in usage and usage['cacheHitRate'] is not None:
        value = usage['cacheHitRate']
        if not _finite_number(value) or not 0 <= value <= 1:
            return 'invalid:cacheHitRate'
    request = usage['requestCount']
    completed = usage['completedRequests']
    reported = usage['usageReportedRequests']
    prompt = usage['promptTokens']
    completion = usage['completionTokens']
    total = usage['totalTokens']
    if reported <= 0:
        return 'usage_not_reported'
    if total <= 0:
        return 'token_total_missing'
    if reported > completed:
        return 'reported_exceeds_completed'
    if completed > request:
        return 'completed_exceeds_requests'
    if reported > request:
        return 'reported_exceeds_requests'
    if total != prompt + completion:
        return 'total_mismatch'
    cached = usage.get('cachedPromptTokens')
    cache_miss = usage.get('cacheMissPromptTokens')
    if cached is not None and cache_miss is not None \
            and cache_miss != max(0, prompt - cached):
        return 'cache_components_mismatch'
    return None


def _usage_missing(usage: object) -> bool:
    return _usage_problem(usage) is not None


def _provider_compaction_variables_errors(
        compaction_variables: object, *, active: bool) -> list[str]:
    if not isinstance(compaction_variables, dict):
        return ['variables_mismatch:compaction']
    errors = []
    if set(compaction_variables) != COMPACTION_VARIABLE_KEYS:
        errors.append('variables_mismatch:compaction:schema')
    mode = compaction_variables.get('mode')
    requested = compaction_variables.get('requestedMode')
    if active:
        if mode not in {'local', 'native'}:
            errors.append('variables_mismatch:compaction:mode')
        if requested not in {'local', 'native'} or requested != mode:
            errors.append('variables_mismatch:compaction:requestedMode')
    elif mode != 'off' or requested != 'off':
        errors.append('variables_mismatch:compaction:mode')
    for key in ('windowKnown', 'outputReserveKnown'):
        if compaction_variables.get(key) is not True:
            errors.append(f'variables_mismatch:compaction:{key}')
    if active:
        if compaction_variables.get('failClosedReason') is not None:
            errors.append('variables_mismatch:compaction:failClosedReason')
        if compaction_variables.get('windowSource') not in {'env', 'model', 'env+model'}:
            errors.append('variables_mismatch:compaction:windowSource')
    else:
        if compaction_variables.get('failClosedReason') is not None \
                or not isinstance(compaction_variables.get('windowSource'), str):
            errors.append('variables_mismatch:compaction:windowSource')
    for key, minimum in (('effectiveWindowTokens', 1), ('bufferTokens', 0),
                         ('keepTokens', 0), ('outputReserveTokens', 0)):
        value = compaction_variables.get(key)
        if not _is_int(value) or value < minimum:
            errors.append(f'variables_mismatch:compaction:{key}')
    if not _finite_number(compaction_variables.get('bufferRatio')) \
            or not 0 <= compaction_variables['bufferRatio'] <= 100:
        errors.append('variables_mismatch:compaction:bufferRatio')
    window = compaction_variables.get('effectiveWindowTokens')
    buffer_tokens = compaction_variables.get('bufferTokens')
    keep_tokens = compaction_variables.get('keepTokens')
    reserve = compaction_variables.get('outputReserveTokens')
    if all(_is_int(value) for value in (window, buffer_tokens, keep_tokens, reserve)):
        available = max(0, window - buffer_tokens - reserve)
        if keep_tokens > available:
            errors.append('variables_mismatch:compaction:keepTokens')
    return errors


def _validate_provider(receipt: dict, *, preflight: list[str] | None = None) -> list[str]:
    errors = list(preflight or [])
    errors.extend(_layout_errors(
        receipt, PROVIDER_TOP_KEYS - {'validation'}, {'validation'}, label='provider'))
    if not (_is_int(receipt.get('schemaVersion')) and receipt['schemaVersion'] == 1):
        errors.append('schema_version_invalid')
    if not (_is_int(receipt.get('issue')) and receipt['issue'] == 582):
        errors.append('issue_invalid')
    if receipt.get('mode') != 'provider':
        errors.append('mode_invalid')
    if receipt.get('approvalId') in (None, '') and 'missing_approval_id' not in errors:
        errors.append('missing_approval_id')
    if not _valid_commit_sha(receipt.get('codeSha')):
        errors.append('code_sha_invalid')
    if receipt.get('worktreeDirty') is not False and 'dirty_worktree' not in errors:
        errors.append('dirty_worktree')
    task = receipt.get('task')
    if not _schema_keys(task, {'id', 'digest', 'turns'}) \
            or not isinstance(task, dict) or task.get('id') != TASK_ID \
            or task.get('digest') != TASK_DIGEST \
            or not _is_int(task.get('turns')) \
            or task.get('turns') != len(TASK_PROMPTS):
        errors.append('task_mismatch')
    if _contains_raw_trace({
            key: value for key, value in receipt.items()
            if key not in {'runs', 'baselineRuns'}}):
        errors.append('raw_trace_embedded')
    runs = receipt.get('runs')
    if not isinstance(runs, list) or len(runs) != PROVIDER_RUNS:
        errors.append('provider_runs_invalid')
        return errors
    baseline_runs = receipt.get('baselineRuns')
    if not isinstance(baseline_runs, list) or len(baseline_runs) != PROVIDER_RUNS:
        errors.append('baseline_runs_invalid')
    variables = receipt.get('variables')
    if not isinstance(variables, dict):
        errors.append('variables_missing')
        baseline = None
        baseline_variables_digest = None
    else:
        errors.extend(_layout_errors(variables, PROVIDER_VARIABLE_KEYS, label='variables'))
        baseline = _json_digest(variables)
        baseline_variables_digest = _json_digest(_baseline_variables(variables))
        if variables.get('approvalId') != receipt.get('approvalId') \
                or not isinstance(variables.get('approvalId'), str):
            errors.append('variables_mismatch:approvalId')
        if variables.get('taskId') != TASK_ID:
            errors.append('variables_mismatch:taskId')
        if variables.get('taskDigest') != TASK_DIGEST:
            errors.append('variables_mismatch:taskDigest')
        if variables.get('runtime') != 'default':
            errors.append('variables_mismatch:runtime')
        if not isinstance(variables.get('harness'), str) or not variables['harness'].strip():
            errors.append('variables_mismatch:harness')
        if not isinstance(variables.get('model'), str) or not variables['model'].strip():
            errors.append('variables_mismatch:model')
        errors.extend(_provider_compaction_variables_errors(
            variables.get('compaction'), active=True))
        pricing = variables.get('pricing')
        if not isinstance(pricing, dict) \
                or set(pricing) != {'inputPerMillion', 'outputPerMillion'}:
            errors.append('variables_mismatch:pricing')
        else:
            for key in ('inputPerMillion', 'outputPerMillion'):
                if not _finite_number(pricing.get(key), minimum=0):
                    errors.append(f'variables_mismatch:pricing:{key}')
    reported_baseline_variables = receipt.get('baselineVariables')
    if not isinstance(reported_baseline_variables, dict):
        errors.append('baseline_variables_missing')
    elif baseline_variables_digest is not None \
            and _json_digest(reported_baseline_variables) != baseline_variables_digest:
        errors.append('baseline_variables_mismatch')
    elif isinstance(reported_baseline_variables.get('compaction'), dict):
        errors.extend(_provider_compaction_variables_errors(
            reported_baseline_variables['compaction'], active=False))
    _validate_provider_runs(runs, baseline, COMPACTED_QUALITY_CHECKS, errors)
    if isinstance(baseline_runs, list):
        _validate_provider_runs(
            baseline_runs, baseline_variables_digest, BASELINE_QUALITY_CHECKS, errors,
            baseline=True)
    cost = receipt.get('cost')
    if not _schema_keys(cost, {'currency', 'runs', 'baselineRuns', 'totalUsd'}) \
            or not isinstance(cost, dict) or cost.get('currency') != 'USD' \
            or not _finite_number(cost.get('totalUsd'), minimum=0):
        errors.append('cost_total_missing')
    else:
        all_runs = [*runs, *(baseline_runs if isinstance(baseline_runs, list) else [])]
        for key, expected_runs in (('runs', runs), ('baselineRuns', baseline_runs)):
            cost_runs = cost.get(key)
            if not isinstance(cost_runs, list) or not isinstance(expected_runs, list) \
                    or len(cost_runs) != len(expected_runs):
                errors.append(f'cost_{key}_invalid')
                continue
            for index, run in enumerate(expected_runs):
                value = run.get('costUsd') if isinstance(run, dict) else None
                entry = cost_runs[index]
                if not _schema_keys(entry, {'run', 'costUsd'}) \
                        or not isinstance(entry, dict) \
                        or not _is_int(entry.get('run')) or entry.get('run') != index + 1 \
                        or not _finite_number(entry.get('costUsd'), minimum=0) \
                        or not _same_json(entry.get('costUsd'), value):
                    errors.append(f'cost_{key}_invalid')
        expected = [
            run.get('costUsd') for run in all_runs
            if isinstance(run, dict) and _finite_number(run.get('costUsd'), minimum=0)
        ]
        if len(expected) == len(all_runs) and len(expected) == 2 * PROVIDER_RUNS:
            if not _finite_number(cost.get('totalUsd')) \
                    or round(sum(expected), 6) != round(float(cost['totalUsd']), 6):
                errors.append('cost_total_mismatch')
    return errors

def _recompute_turn_checks(turns: list[dict]) -> tuple[dict, list[str]]:
    errors = []
    checks = {
        'allRepliesComplete': True,
        'allMarkersPresent': True,
        'auditLinesExact': True,
        'wordCountsSufficient': True,
        'usagePresentEveryTurn': True,
        'usageReported': False,
        'compactionObserved': False,
        'noCompactionObserved': False,
    }
    for index, turn in enumerate(turns):
        step = index + 1
        label = f'turn:{step}'
        if not isinstance(turn, dict):
            errors.append(f'{label}:types')
            continue
        if set(turn) != PROVIDER_TURN_KEYS:
            errors.append(f'{label}:schema')
        if not _is_int(turn.get('turn')) or turn.get('turn') != step:
            errors.append(f'{label}:number')
        marker = f'[CALIBRATION-{step}-DONE]'
        audit = _audit_line(step)
        completed = turn.get('completed')
        status = turn.get('status')
        marker_present = turn.get('markerPresent')
        audit_exact = turn.get('auditLineExact')
        word_count = turn.get('wordCount')
        reply_chars = turn.get('replyChars')
        reply_text = turn.get('replyText')
        if not isinstance(turn.get('turnId'), str) or not turn['turnId'].strip():
            errors.append(f'{label}:turnId')
        if not isinstance(completed, bool) or not isinstance(marker_present, bool) \
                or not isinstance(audit_exact, bool) \
                or not isinstance(status, str) \
                or not _is_int(word_count) or not _is_int(reply_chars) \
                or not isinstance(reply_text, str):
            errors.append(f'{label}:types')
            continue
        if word_count < 0 or reply_chars < 0 or word_count > reply_chars:
            errors.append(f'{label}:counts')
        if completed is True and (status != 'complete' or reply_chars <= 0):
            errors.append(f'{label}:contradiction:completed')
        if marker_present is True and reply_chars < len(marker):
            errors.append(f'{label}:contradiction:markerPresent')
        if audit_exact is True and (not marker_present or reply_chars < len(audit)):
            errors.append(f'{label}:contradiction:auditLineExact')
        computed_completed = status == 'complete' and bool(reply_text.strip())
        computed_marker = marker in reply_text
        computed_audit = _audit_line_present(reply_text, step)
        computed_words = _word_count(reply_text)
        computed_chars = len(reply_text)
        for key, expected in (
            ('completed', computed_completed),
            ('markerPresent', computed_marker),
            ('auditLineExact', computed_audit),
            ('wordCount', computed_words),
            ('replyChars', computed_chars),
        ):
            if not _same_json(turn.get(key), expected):
                errors.append(f'{label}:evidence_mismatch:{key}')
        if not computed_completed or not (completed and status == 'complete' and reply_chars > 0):
            checks['allRepliesComplete'] = False
        if not computed_marker or not marker_present:
            checks['allMarkersPresent'] = False
        if not computed_audit or not audit_exact:
            checks['auditLinesExact'] = False
        if not (computed_words >= MIN_REPLY_WORDS and computed_words <= computed_chars) \
                or not (word_count >= MIN_REPLY_WORDS and word_count <= reply_chars):
            checks['wordCountsSufficient'] = False
        usage = turn.get('usage')
        if not isinstance(usage, dict) or _usage_missing(usage):
            checks['usagePresentEveryTurn'] = False
    return checks, errors


def _validate_provider_run_evidence(run: dict, label: str, required_checks: tuple[str, ...],
                                    errors: list[str]) -> None:
    turns = run.get('turns')
    if not isinstance(turns, list) or len(turns) != len(TASK_PROMPTS) \
            or any(not isinstance(turn, dict) for turn in turns):
        return
    computed_checks, turn_errors = _recompute_turn_checks(turns)
    for error in turn_errors:
        errors.append(f'{label}:turn_evidence_{error}')
    usage_total = _usage_total(turns)
    computed_checks['usageReported'] = usage_total is not None
    reported_usage = run.get('usage')
    reported_turns = reported_usage.get('turns') if isinstance(reported_usage, dict) else None
    reported_total = reported_usage.get('total') if isinstance(reported_usage, dict) else None
    if not isinstance(reported_usage, dict) \
            or set(reported_usage) != {'turns', 'total'} \
            or not isinstance(reported_turns, list) \
            or len(reported_turns) != len(turns):
        errors.append(f'{label}:usage_mismatch')
    else:
        for entry, turn in zip(reported_turns, turns):
            if not _schema_keys(entry, {'turn', 'usage'}) \
                    or not isinstance(entry, dict) \
                    or not _is_int(entry.get('turn')) \
                    or not _is_int(turn.get('turn')) \
                    or entry.get('turn') != turn.get('turn') \
                    or not _same_json(entry.get('usage'), turn.get('usage')):
                errors.append(f'{label}:usage_mismatch')
        if usage_total is None or not _schema_keys(
                reported_total, set(USAGE_REQUIRED_KEYS),
                set(USAGE_TOTAL_KEYS) - set(USAGE_REQUIRED_KEYS)) \
                or not _same_json(reported_total, usage_total):
            errors.append(f'{label}:usage_total_mismatch')
    compaction_report = run.get('compaction')
    events = compaction_report.get('events') if isinstance(compaction_report, dict) else None
    if not isinstance(compaction_report, dict) \
            or set(compaction_report) != PROVIDER_COMPACTION_KEYS \
            or not isinstance(events, list) \
            or any(not _compaction_event_schema_ok(event) for event in events):
        errors.append(f'{label}:compaction_events_invalid')
        computed_report = None
    elif _contains_raw_trace(events):
        errors.append(f'{label}:raw_trace_embedded')
        computed_report = None
    else:
        computed_report = compaction.compaction_report(events)
        expected = {
            'localCompactionCount': computed_report['localCompactionCount'],
            'harnessCompactionCount': computed_report['compactionCount'],
            'totalCompactionCount': computed_report['totalCompactionCount'],
            'sessionRebuildCount': computed_report['sessionRebuildCount'],
        }
        if any(not _is_int(compaction_report.get(key))
               or not _same_json(compaction_report.get(key), value)
               for key, value in expected.items()):
            errors.append(f'{label}:compaction_counts_mismatch')
    if computed_report is not None:
        computed_checks['compactionObserved'] = computed_report['totalCompactionCount'] >= 1
        computed_checks['noCompactionObserved'] = computed_report['totalCompactionCount'] == 0
    computed_completed = all(
        turn.get('completed') is True and turn.get('markerPresent') is True
        for turn in turns)
    computed_rate = round(sum(
        1 for turn in turns
        if turn.get('completed') is True and turn.get('markerPresent') is True) / len(turns), 4)
    if run.get('completed') is not computed_completed \
            or not _finite_number(run.get('completionRate')) \
            or not _same_json(run.get('completionRate'), computed_rate):
        errors.append(f'{label}:completion_mismatch')
    run_variables = run.get('variables')
    pricing = run_variables.get('pricing') if isinstance(run_variables, dict) else None
    expected_cost = None
    if isinstance(pricing, dict) and all(
            _finite_number(pricing.get(key), minimum=0)
            for key in ('inputPerMillion', 'outputPerMillion')):
        expected_cost = _cost(turns, pricing)
    if expected_cost is None or not _same_json(run.get('costUsd'), expected_cost):
        errors.append(f'{label}:cost_mismatch')
    quality = run.get('quality')
    checks = quality.get('checks') if isinstance(quality, dict) else None
    if not isinstance(quality, dict) or set(quality) != {'checks', 'allPassed'} \
            or quality.get('allPassed') is not True \
            or not isinstance(checks, dict) \
            or set(checks) != set(required_checks) \
            or any(checks.get(key) is not True for key in required_checks) \
            or any(value is not True for value in checks.values()) \
            or any(key not in computed_checks or checks[key] is not computed_checks[key]
                   for key in checks) \
            or any(checks.get(key) is not computed_checks.get(key)
                   for key in required_checks):
        errors.append(f'{label}:quality_failed')


def _validate_provider_runs(runs: list, expected_variables_digest: str | None,
                            required_checks: tuple[str, ...], errors: list[str], *,
                            baseline: bool = False) -> None:
    prefix = 'baseline:' if baseline else ''
    for index, run in enumerate(runs):
        label = f'{prefix}run:{index + 1}'
        if not isinstance(run, dict):
            errors.append(f'{label}:invalid')
            continue
        if set(run) != PROVIDER_RUN_KEYS:
            errors.append(f'{label}:schema_invalid')
        if _contains_raw_trace(run):
            errors.append(f'{label}:raw_trace_embedded')
        if not _is_int(run.get('run')) or run.get('run') != index + 1:
            errors.append(f'{label}:number_invalid')
        if expected_variables_digest is not None \
                and _json_digest(run.get('variables')) != expected_variables_digest:
            errors.append(f'{label}:variables_mismatch')
        if run.get('completed') is not True or not _finite_number(run.get('completionRate')) \
                or run.get('completionRate') != 1.0:
            errors.append(f'{label}:incomplete')
        quality = run.get('quality')
        checks = quality.get('checks') if isinstance(quality, dict) else None
        if not isinstance(quality, dict) or set(quality) != {'checks', 'allPassed'} \
                or quality.get('allPassed') is not True \
                or not isinstance(checks, dict) \
                or set(checks) != set(required_checks) \
                or any(value is not True for value in checks.values()):
            errors.append(f'{label}:quality_failed')
        compaction_report = run.get('compaction')
        report_valid = isinstance(compaction_report, dict) \
            and set(compaction_report) == PROVIDER_COMPACTION_KEYS \
            and all(_is_int(compaction_report.get(key)) and compaction_report[key] >= 0
                    for key in ('localCompactionCount', 'harnessCompactionCount',
                                'totalCompactionCount', 'sessionRebuildCount'))
        if not report_valid:
            if baseline:
                errors.append(f'{label}:compaction_observed')
            else:
                errors.append(f'{label}:zero_compaction')
            total_compactions = 0
        else:
            total_compactions = compaction_report['totalCompactionCount']
            if baseline:
                if any(compaction_report.get(key) != 0 for key in (
                        'totalCompactionCount', 'localCompactionCount',
                        'harnessCompactionCount', 'sessionRebuildCount')):
                    errors.append(f'{label}:compaction_observed')
            elif total_compactions < 1:
                errors.append(f'{label}:zero_compaction')
        usage = run.get('usage')
        if not isinstance(usage, dict) or set(usage) != {'turns', 'total'} \
                or _usage_missing(usage.get('total')):
            errors.append(f'{label}:usage_missing')
        turns = run.get('turns')
        if not isinstance(turns, list) or len(turns) != len(TASK_PROMPTS):
            errors.append(f'{label}:turns_invalid')
        else:
            if any(not isinstance(turn, dict) or set(turn) != PROVIDER_TURN_KEYS
                   for turn in turns):
                errors.append(f'{label}:turns_invalid')
            if any(not isinstance(turn, dict) or _usage_missing(turn.get('usage'))
                   for turn in turns):
                errors.append(f'{label}:turn_usage_missing')
            if any(not isinstance(turn, dict) or turn.get('completed') is not True
                   or turn.get('markerPresent') is not True for turn in turns):
                errors.append(f'{label}:turns_incomplete')
        if not _finite_number(run.get('costUsd'), minimum=0):
            errors.append(f'{label}:cost_missing')
        if not _valid_sha256_digest(run.get('rawTraceHash')):
            errors.append(f'{label}:raw_trace_hash_invalid')
        _validate_provider_run_evidence(run, label, required_checks, errors)

def validate_receipt(receipt: object) -> list[str]:
    if not isinstance(receipt, dict):
        return ['receipt_not_object']
    mode = receipt.get('mode')
    if mode == 'deterministic':
        return _validate_deterministic(receipt)
    if mode == 'provider':
        return _validate_provider(receipt)
    return ['mode_invalid']


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('deterministic', 'provider'))
    parser.add_argument('--validate', type=Path)
    parser.add_argument('--raw-out', type=Path)
    parser.add_argument('--approval-id')
    parser.add_argument('--provider-config', type=Path)
    args = parser.parse_args(argv)
    if args.validate is not None:
        receipt = json.loads(args.validate.read_text(encoding='utf-8'))
        errors = validate_receipt(receipt)
        print(json.dumps({'valid': not errors, 'errors': errors}, ensure_ascii=False))
        return 0 if not errors else 1
    if args.mode == 'deterministic':
        receipt = deterministic_receipt()
        errors = validate_receipt(receipt)
        receipt['validation'] = {'valid': not errors, 'errors': errors}
    elif args.mode == 'provider':
        if not args.approval_id or args.provider_config is None:
            parser.error('--approval-id and --provider-config are required in provider mode')
        if args.raw_out is None:
            parser.error('--raw-out is required in provider mode')
        try:
            provider_config = json.loads(args.provider_config.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            print(f'provider config error: {error}', file=sys.stderr)
            return 2
        receipt, errors = run_provider_benchmark(provider_config, args.approval_id)
    else:
        parser.error('--mode deterministic|provider or --validate is required')
    payload = _canonical(receipt)
    if args.raw_out is not None:
        args.raw_out.parent.mkdir(parents=True, exist_ok=True)
        args.raw_out.write_bytes(payload)
    if args.mode == 'provider':
        sys.stdout.buffer.write(_canonical(sanitized_provider_summary(receipt, payload)))
    else:
        sys.stdout.buffer.write(payload)
    return 0 if not errors else 1


if __name__ == '__main__':
    raise SystemExit(main())
