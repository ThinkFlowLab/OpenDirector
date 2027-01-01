import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.fixture(scope='module')
def script():
    path = Path(__file__).resolve().parents[3] / 'scripts' / 'bench_compaction_calibration.py'
    spec = importlib.util.spec_from_file_location('bench_compaction_calibration', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pytestmark = pytest.mark.cpu


def _variables(script, approval_id='approved-run'):
    return {
        'approvalId': approval_id,
        'taskId': script.TASK_ID,
        'taskDigest': script.TASK_DIGEST,
        'runtime': 'default',
        'harness': 'fixture-harness',
        'model': 'fixture-model',
        'compaction': {
            'mode': 'local',
            'requestedMode': 'local',
            'windowKnown': True,
            'windowSource': 'env',
            'failClosedReason': None,
            'bufferRatio': 0.15,
            'bufferTokens': 150000,
            'keepTokens': 15000,
            'effectiveWindowTokens': 1000000,
            'outputReserveKnown': True,
            'outputReserveTokens': 0,
        },
        'pricing': {'inputPerMillion': 1.0, 'outputPerMillion': 2.0},
    }


def _run(script, variables, index):
    usage = {
        'requestCount': 1,
        'completedRequests': 1,
        'usageReportedRequests': 1,
        'promptTokens': 100,
        'completionTokens': 200,
        'totalTokens': 300,
    }
    baseline = variables['compaction']['mode'] == 'off'
    turns = []
    for turn in range(1, len(script.TASK_PROMPTS) + 1):
        reply = ' '.join(['detail'] * 900) + '\n' + script._audit_line(turn)
        turns.append({
            'turn': turn,
            'turnId': f'00000000-0000-0000-0000-{index:012d}',
            'completed': True,
            'markerPresent': f'[CALIBRATION-{turn}-DONE]' in reply,
            'auditLineExact': script._audit_line_present(reply, turn),
            'wordCount': script._word_count(reply),
            'replyChars': len(reply),
            'replyText': reply,
            'status': 'complete',
            'usage': dict(usage),
        })
    required = (script.BASELINE_QUALITY_CHECKS if baseline
                else script.COMPACTED_QUALITY_CHECKS)
    count = 0 if baseline else 1
    events = [] if baseline else [
        {'type': 'compaction', 'source': 'local', 'counted': True, 'phase': 'compacted'},
        {'type': 'session.rebuild', 'source': 'local'},
    ]
    return {
        'run': index + 1,
        'completed': True,
        'completionRate': 1.0,
        'quality': {
            'checks': {key: True for key in required},
            'allPassed': True,
        },
        'turns': turns,
        'usage': {
            'turns': [{'turn': turn['turn'], 'usage': turn['usage']} for turn in turns],
            'total': script._usage_total(turns),
        },
        'compaction': {
            'localCompactionCount': count,
            'harnessCompactionCount': 0,
            'totalCompactionCount': count,
            'sessionRebuildCount': count,
            'events': events,
        },
        'costUsd': script._cost(turns, variables['pricing']),
        'rawTraceHash': 'sha256:' + 'a' * 64,
        'variables': variables,
    }


def _receipt(script, *, runs=None, baseline_runs=None, variables=None,
             dirty=False, approval_id='approved-run'):
    variables = variables or _variables(script, approval_id)
    baseline_variables = script._baseline_variables(variables)
    if runs is None:
        runs = [_run(script, variables, index) for index in range(3)]
    if baseline_runs is None:
        baseline_runs = [_run(script, baseline_variables, index) for index in range(3)]
    all_runs = [*runs, *baseline_runs]
    costs = [run.get('costUsd') if isinstance(run, dict) else None for run in all_runs]
    total = (round(sum(costs), 6)
             if all(isinstance(value, (int, float)) and not isinstance(value, bool)
                    for value in costs) else None)
    return {
        'schemaVersion': 1,
        'issue': 582,
        'mode': 'provider',
        'approvalId': approval_id,
        'codeSha': 'b' * 40,
        'worktreeDirty': dirty,
        'task': {
            'id': script.TASK_ID,
            'digest': script.TASK_DIGEST,
            'turns': len(script.TASK_PROMPTS),
        },
        'variables': variables,
        'baselineVariables': baseline_variables,
        'runs': runs,
        'baselineRuns': baseline_runs,
        'cost': {
            'currency': 'USD',
            'runs': [
                {'run': index + 1,
                 'costUsd': run.get('costUsd') if isinstance(run, dict) else None}
                for index, run in enumerate(runs)
            ],
            'baselineRuns': [
                {'run': index + 1,
                 'costUsd': run.get('costUsd') if isinstance(run, dict) else None}
                for index, run in enumerate(baseline_runs)
            ],
            'totalUsd': total,
        },
    }


def _cli(script_path, *args):
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join([
        str(script_path.parents[1] / 'packages/core/src'),
        str(script_path.parents[1] / 'apps/api/src'),
    ])
    return subprocess.run(
        [sys.executable, '-P', str(script_path), *args],
        capture_output=True, text=True, env=env, timeout=120,
    )


def test_deterministic_receipt_is_reproducible_and_byte_identical(script, monkeypatch):
    monkeypatch.setattr(script, '_git_state', lambda: ('e' * 40, False))
    first = script.deterministic_receipt()
    second = script.deterministic_receipt()
    assert script._canonical(first) == script._canonical(second)
    assert first['determinism']['runs'] == 3
    assert first['determinism']['byteIdentical'] is True
    assert first['determinism']['digest'].startswith('sha256:')
    assert script.validate_receipt(first) == []
    assert first['task']['allPassed'] is True
    assert first['task']['completionRate'] == 1.0
    assert all(first['task']['checks'].values())
    assert first['task']['checks']['providerCredentialRedacted'] is True
    assert first['task']['checks']['providerCheckpointPreserved'] is True
    assert first['task']['checks']['mandatoryLedgerValid'] is True
    assert first['task']['checks']['distinctCompactionCheckpoints'] is True
    assert first['compaction']['localCompactionCount'] == 3
    assert len(set(first['compaction']['eventsByTurn'])) == 3
    triggered = [metric for metric in first['turnMetrics']
                 if metric['compactionTriggered']]
    assert len({metric['summaryId'] for metric in triggered}) == 3
    assert len({metric['throughTurnId'] for metric in triggered}) == 3
    assert first['compaction']['sessionRebuildCount'] == \
        first['compaction']['localCompactionCount']
    assert first['occupancy']['firstTriggered']['compactionTriggered'] is True
    assert first['occupancy']['firstTriggered']['selectedTokens'] < \
        first['occupancy']['firstTriggered']['fullHistoryTokens']
    assert first['cacheRebuildCost']['rebuildCount'] == \
        first['compaction']['sessionRebuildCount']
    assert 'timestamp' not in script._canonical(first).decode('utf-8')


def test_deterministic_cli_writes_identical_receipts(tmp_path):
    script_path = Path(__file__).resolve().parents[3] / 'scripts' / 'bench_compaction_calibration.py'
    first_path = tmp_path / 'first.json'
    second_path = tmp_path / 'second.json'
    first = _cli(script_path, '--mode', 'deterministic', '--raw-out', str(first_path))
    second = _cli(script_path, '--mode', 'deterministic', '--raw-out', str(second_path))
    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    assert first.stdout == second.stdout
    assert first_path.read_bytes() == second_path.read_bytes() == first.stdout.encode('utf-8')
    receipt = json.loads(first.stdout)
    assert receipt['validation'] == {'valid': True, 'errors': []}
    validated = _cli(script_path, '--validate', str(first_path))
    assert validated.returncode == 0, validated.stderr
    assert json.loads(validated.stdout) == {'valid': True, 'errors': []}


def test_valid_provider_receipt_passes_validation(script):
    assert script.validate_receipt(_receipt(script)) == []


def test_validation_rejects_zero_compaction(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[1]['compaction']['totalCompactionCount'] = 0
    errors = script.validate_receipt(_receipt(script, runs=runs))
    assert 'run:2:zero_compaction' in errors


def test_validation_rejects_dirty_worktree(script):
    errors = script.validate_receipt(_receipt(script, dirty=True))
    assert 'dirty_worktree' in errors


def test_validation_rejects_variable_mismatch(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[0]['variables'] = {**variables, 'model': 'different-model'}
    errors = script.validate_receipt(_receipt(script, runs=runs))
    assert 'run:1:variables_mismatch' in errors


def test_validation_rejects_missing_usage(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[2]['turns'][4]['usage'] = None
    runs[2]['usage']['total']['usageReportedRequests'] = 0
    errors = script.validate_receipt(_receipt(script, runs=runs))
    assert 'run:3:usage_missing' in errors
    assert 'run:3:turn_usage_missing' in errors


def test_validation_rejects_embedded_raw_trace_and_missing_approval(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[0]['rawTrace'] = 'sensitive raw trace'
    receipt = _receipt(script, runs=runs)
    del receipt['approvalId']
    errors = script.validate_receipt(receipt)
    assert 'missing_approval_id' in errors
    assert 'run:1:raw_trace_embedded' in errors


def test_invalid_receipt_cli_exits_nonzero(tmp_path):
    script_path = Path(__file__).resolve().parents[3] / 'scripts' / 'bench_compaction_calibration.py'
    receipt_path = tmp_path / 'invalid.json'
    receipt_path.write_text(json.dumps({'mode': 'provider', 'worktreeDirty': True}), encoding='utf-8')
    result = _cli(script_path, '--validate', str(receipt_path))
    assert result.returncode == 1
    assert json.loads(result.stdout)['valid'] is False
    assert json.loads(result.stdout)['errors']


def test_provider_benchmark_rejects_dirty_worktree_before_running(script, monkeypatch):
    called = []
    monkeypatch.setattr(script, '_git_state', lambda: ('c' * 40, True))
    monkeypatch.setattr(script, 'run_provider_once', lambda *args: called.append(args))
    config = {
        'modelConfig': {'url': 'http://127.0.0.1/v1', 'modelId': 'fixture-model'},
        'pricing': {'inputPerMillion': 1.0, 'outputPerMillion': 2.0},
        'compaction': {'mode': 'local', 'effectiveWindowTokens': 1000, 'outputReserveTokens': 0},
        'harness': 'fixture-harness',
    }
    receipt, errors = script.run_provider_benchmark(config, 'approved-run')
    assert called == []
    assert 'dirty_worktree' in errors
    assert receipt['runs'] == []
    assert receipt['validation']['valid'] is False


def test_provider_benchmark_runs_three_independent_valid_runs(script, monkeypatch):
    calls = []
    monkeypatch.setattr(script, '_git_state', lambda: ('d' * 40, False))

    def fake_run(config, approval_id, run_index, variables):
        mode = variables['compaction']['mode']
        assert config['compaction']['mode'] == mode
        calls.append((approval_id, run_index, mode))
        return _run(script, variables, run_index)

    monkeypatch.setattr(script, 'run_provider_once', fake_run)
    config = {
        'modelConfig': {'url': 'http://127.0.0.1/v1', 'modelId': 'fixture-model'},
        'pricing': {'inputPerMillion': 1.0, 'outputPerMillion': 2.0},
        'compaction': {'mode': 'local', 'effectiveWindowTokens': 1000, 'outputReserveTokens': 0},
        'harness': 'fixture-harness',
    }
    receipt, errors = script.run_provider_benchmark(config, 'approved-run')
    assert errors == []
    assert calls == [
        ('approved-run', 0, 'local'),
        ('approved-run', 1, 'local'),
        ('approved-run', 2, 'local'),
        ('approved-run', 0, 'off'),
        ('approved-run', 1, 'off'),
        ('approved-run', 2, 'off'),
    ]
    assert len(receipt['runs']) == 3
    assert len(receipt['baselineRuns']) == 3
    assert receipt['baselineVariables']['compaction']['mode'] == 'off'
    assert receipt['baselineVariables']['compaction']['requestedMode'] == 'off'
    assert receipt['variables']['compaction']['mode'] == 'local'
    assert receipt['validation'] == {'valid': True, 'errors': []}
    assert receipt['variables']['taskDigest'] == script.TASK_DIGEST
    assert receipt['variables']['approvalId'] == 'approved-run'
    assert receipt['runs'][0]['costUsd'] == pytest.approx(0.006)
    assert receipt['cost']['totalUsd'] == pytest.approx(0.036)
    assert 'rawTrace' not in receipt['runs'][0]


def test_validation_rejects_deterministic_dirty_worktree_and_invalid_code_sha(
        script, monkeypatch):
    monkeypatch.setattr(script, '_git_state', lambda: ('e' * 40, False))
    payload = script.deterministic_receipt()
    for field, value, error in (
        ('worktreeDirty', True, 'dirty_worktree'),
        ('codeSha', 'not-a-sha', 'code_sha_invalid'),
    ):
        changed = json.loads(json.dumps(payload))
        changed[field] = value
        changed['determinism']['digest'] = script._json_digest(
            script._deterministic_base(changed))
        assert error in script.validate_receipt(changed)


def test_validation_rejects_malformed_provider_turns(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[0]['turns'] = ['not-a-turn'] * len(script.TASK_PROMPTS)
    errors = script.validate_receipt(_receipt(script, runs=runs))
    assert 'run:1:turns_invalid' in errors
    assert 'run:1:turns_incomplete' in errors


def test_validation_rejects_bad_trace_hash_and_receipt_raw_trace(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[1]['rawTraceHash'] = 'sha256:' + 'z' * 64
    receipt = _receipt(script, runs=runs)
    receipt['rawTrace'] = 'leaked'
    errors = script.validate_receipt(receipt)
    assert 'run:2:raw_trace_hash_invalid' in errors
    assert 'raw_trace_embedded' in errors


def test_validation_rejects_provider_task_variables_quality_and_cost_tampering(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[0]['quality']['checks'] = {'allRepliesComplete': False}
    receipt = _receipt(script, runs=runs)
    receipt['task']['id'] = 'other-task'
    receipt['cost']['totalUsd'] = 99.0
    errors = script.validate_receipt(receipt)
    assert 'task_mismatch' in errors
    assert 'run:1:quality_failed' in errors
    assert 'cost_total_mismatch' in errors

    bad_variables = {**_variables(script), 'runtime': 'codex'}
    receipt = _receipt(script, variables=bad_variables,
                       runs=[_run(script, bad_variables, index) for index in range(3)])
    assert 'variables_mismatch:runtime' in script.validate_receipt(receipt)


def test_validation_recomputes_provider_costs_from_usage_and_frozen_pricing(script):
    receipt = _receipt(script, variables=_variables(script))
    assert script.validate_receipt(receipt) == []
    zeroed = json.loads(json.dumps(receipt))
    for run in [*zeroed['runs'], *zeroed['baselineRuns']]:
        run['costUsd'] = 0.0
    for entry in [*zeroed['cost']['runs'], *zeroed['cost']['baselineRuns']]:
        entry['costUsd'] = 0.0
    zeroed['cost']['totalUsd'] = 0.0
    errors = script.validate_receipt(zeroed)
    assert 'run:1:cost_mismatch' in errors
    assert 'baseline:run:1:cost_mismatch' in errors


def test_validation_recomputes_quality_from_stored_reply_text(script):
    receipt = _receipt(script, variables=_variables(script))
    assert script.validate_receipt(receipt) == []
    changed = json.loads(json.dumps(receipt))
    turn = changed['runs'][0]['turns'][0]
    turn['replyText'] = '[CALIBRATION-1-DONE]'
    errors = script.validate_receipt(changed)
    assert 'run:1:turn_evidence_turn:1:evidence_mismatch:auditLineExact' in errors
    assert 'run:1:turn_evidence_turn:1:evidence_mismatch:wordCount' in errors
    assert 'run:1:turn_evidence_turn:1:evidence_mismatch:replyChars' in errors
    assert 'run:1:quality_failed' in errors

    forged = json.loads(json.dumps(receipt))
    turn = forged['runs'][0]['turns'][0]
    text = '[CALIBRATION-1-DONE]'
    turn['replyText'] = text
    turn['wordCount'] = script._word_count(text)
    turn['replyChars'] = len(text)
    turn['auditLineExact'] = False
    turn['markerPresent'] = True
    errors = script.validate_receipt(forged)
    assert not any(':evidence_mismatch:' in error for error in errors)
    assert 'run:1:quality_failed' in errors

    missing = json.loads(json.dumps(receipt))
    missing['runs'][0]['turns'][0].pop('replyText')
    assert 'run:1:turn_evidence_turn:1:types' in script.validate_receipt(missing)


def test_provider_benchmark_rejects_non_default_runtime_before_running(script, monkeypatch):
    called = []
    monkeypatch.setattr(script, '_git_state', lambda: ('c' * 40, False))
    monkeypatch.setattr(script, 'run_provider_once', lambda *args: called.append(args))
    config = {
        'runtime': 'codex',
        'runtimeModel': 'gpt-5.1-codex',
        'modelConfig': {'url': 'http://127.0.0.1/v1', 'modelId': 'fixture-model'},
        'pricing': {'inputPerMillion': 1.0, 'outputPerMillion': 2.0},
        'compaction': {'mode': 'local', 'effectiveWindowTokens': 1000, 'outputReserveTokens': 0},
        'harness': 'codex',
    }
    receipt, errors = script.run_provider_benchmark(config, 'approved-run')
    assert called == []
    assert 'provider_runtime_usage_unavailable' in errors
    assert receipt['variables']['model'] == 'gpt-5.1-codex'
    assert receipt['validation']['valid'] is False



def test_validation_rejects_marker_only_or_missing_quality_checks(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[0]['quality'] = {'checks': {'allMarkersPresent': True}, 'allPassed': True}
    baseline_runs = [_run(script, script._baseline_variables(variables), index)
                     for index in range(3)]
    baseline_runs[1]['quality'] = {'checks': {'allMarkersPresent': True}, 'allPassed': True}
    errors = script.validate_receipt(
        _receipt(script, runs=runs, baseline_runs=baseline_runs))
    assert 'run:1:quality_failed' in errors
    assert 'baseline:run:2:quality_failed' in errors


def test_validation_requires_baseline_runs_and_zero_baseline_compaction(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    receipt = _receipt(script, runs=runs)
    receipt.pop('baselineRuns')
    assert 'baseline_runs_invalid' in script.validate_receipt(receipt)

    baseline_runs = [_run(script, script._baseline_variables(variables), index)
                     for index in range(3)]
    baseline_runs[0]['compaction']['totalCompactionCount'] = 1
    errors = script.validate_receipt(_receipt(script, runs=runs, baseline_runs=baseline_runs))
    assert 'baseline:run:1:compaction_observed' in errors


def test_validation_rejects_baseline_variable_drift(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    baseline_runs = [_run(script, script._baseline_variables(variables), index)
                     for index in range(3)]
    baseline_runs[2]['variables'] = variables
    receipt = _receipt(script, runs=runs, baseline_runs=baseline_runs)
    errors = script.validate_receipt(receipt)
    assert 'baseline:run:3:variables_mismatch' in errors

    receipt = _receipt(script, runs=runs)
    receipt['baselineVariables'] = variables
    assert 'baseline_variables_mismatch' in script.validate_receipt(receipt)


def test_provider_benchmark_fails_closed_without_known_model_window(script, monkeypatch):
    called = []
    monkeypatch.setattr(script, '_git_state', lambda: ('d' * 40, False))
    monkeypatch.setattr(script, 'run_provider_once', lambda *args: called.append(args))
    config = {
        'modelConfig': {'url': 'http://127.0.0.1/v1', 'modelId': 'fixture-model'},
        'pricing': {'inputPerMillion': 1.0, 'outputPerMillion': 2.0},
        'compaction': {'mode': 'local'},
        'harness': 'fixture-harness',
    }
    receipt, errors = script.run_provider_benchmark(config, 'approved-run')
    assert called == []
    assert 'compaction_fail_closed:context_window_unknown' in errors
    assert receipt['variables']['compaction']['mode'] == 'off'
    assert receipt['variables']['compaction']['requestedMode'] == 'local'
    assert receipt['validation']['valid'] is False


def test_provider_variables_use_model_context_window_and_output_reserve(script):
    config = {
        'modelConfig': {
            'url': 'http://127.0.0.1/v1',
            'modelId': 'fixture-model',
            'contextWindowTokens': 100000,
            'outputReserveTokens': 4000,
        },
        'pricing': {'inputPerMillion': 1.0, 'outputPerMillion': 2.0},
        'compaction': {'mode': 'local'},
        'harness': 'fixture-harness',
    }
    variables = script.provider_variables(config, 'approved-run')
    assert variables['compaction'] == {
        'mode': 'local',
        'requestedMode': 'local',
        'windowKnown': True,
        'windowSource': 'model',
        'failClosedReason': None,
        'bufferRatio': 0.15,
        'bufferTokens': 15000,
        'keepTokens': 15000,
        'effectiveWindowTokens': 100000,
        'outputReserveKnown': True,
        'outputReserveTokens': 4000,
    }
    baseline = script._baseline_variables(variables)
    assert baseline['compaction']['mode'] == 'off'
    assert baseline['compaction']['requestedMode'] == 'off'
    assert script._preflight_provider(config, 'approved-run') == []

def test_validation_rejects_contradictory_turn_evidence(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[0]['turns'][0]['replyChars'] = 2
    errors = script.validate_receipt(_receipt(script, runs=runs))
    assert 'run:1:turn_evidence_turn:1:contradiction:markerPresent' in errors
    assert 'run:1:turn_evidence_turn:1:counts' in errors
    assert 'run:1:quality_failed' in errors


def test_validation_rejects_self_reported_status_and_quality_contradictions(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[1]['turns'][2]['status'] = 'failed'
    runs[1]['turns'][3]['wordCount'] = 10
    errors = script.validate_receipt(_receipt(script, runs=runs))
    assert 'run:2:turn_evidence_turn:3:contradiction:completed' in errors
    assert 'run:2:quality_failed' in errors


def test_validation_recomputes_usage_totals(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[0]['usage']['total']['totalTokens'] = 999999
    errors = script.validate_receipt(_receipt(script, runs=runs))
    assert 'run:1:usage_total_mismatch' in errors


def test_validation_recomputes_compaction_counts_from_events(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[0]['compaction']['events'] = []
    errors = script.validate_receipt(_receipt(script, runs=runs))
    assert 'run:1:compaction_counts_mismatch' in errors


def test_validation_rejects_snake_case_raw_trace_payload(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[0]['raw_trace'] = json.dumps([{'type': 'delta', 'text': 'hidden'}])
    errors = script.validate_receipt(_receipt(script, runs=runs))
    assert 'run:1:raw_trace_embedded' in errors


def test_validation_rejects_invalid_usage_values_and_extra_totals(script):
    variables = _variables(script)
    negative = [_run(script, variables, index) for index in range(3)]
    negative[0]['turns'][0]['usage']['totalTokens'] = -1
    negative_errors = script.validate_receipt(_receipt(script, runs=negative))
    assert 'run:1:usage_total_mismatch' in negative_errors
    assert 'run:1:quality_failed' in negative_errors

    stringly = [_run(script, variables, index) for index in range(3)]
    stringly[1]['turns'][0]['usage']['promptTokens'] = '100'
    string_errors = script.validate_receipt(_receipt(script, runs=stringly))
    assert 'run:2:usage_total_mismatch' in string_errors
    assert 'run:2:quality_failed' in string_errors

    extra = [_run(script, variables, index) for index in range(3)]
    extra[2]['usage']['total']['bogus'] = 1
    extra_errors = script.validate_receipt(_receipt(script, runs=extra))
    assert 'run:3:usage_total_mismatch' in extra_errors


def test_validation_rejects_contradictory_extra_quality_checks(script):
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[0]['quality']['checks']['noCompactionObserved'] = True
    errors = script.validate_receipt(_receipt(script, runs=runs))
    assert 'run:1:quality_failed' in errors


def test_provider_benchmark_fails_closed_without_output_reserve(script, monkeypatch):
    called = []
    monkeypatch.setattr(script, '_git_state', lambda: ('d' * 40, False))
    monkeypatch.setattr(script, 'run_provider_once', lambda *args: called.append(args))
    config = {
        'modelConfig': {'url': 'http://127.0.0.1/v1', 'modelId': 'fixture-model',
                        'contextWindowTokens': 100000},
        'pricing': {'inputPerMillion': 1.0, 'outputPerMillion': 2.0},
        'compaction': {'mode': 'local'},
        'harness': 'fixture-harness',
    }
    receipt, errors = script.run_provider_benchmark(config, 'approved-run')
    assert called == []
    assert 'compaction_fail_closed:output_reserve_unknown' in errors
    assert receipt['variables']['compaction']['mode'] == 'off'
    assert receipt['variables']['compaction']['requestedMode'] == 'local'
    assert receipt['validation']['valid'] is False
def test_provider_cli_requires_approval_and_config(tmp_path):
    script_path = Path(__file__).resolve().parents[3] / 'scripts' / 'bench_compaction_calibration.py'
    result = _cli(script_path, '--mode', 'provider')
    assert result.returncode == 2
    assert '--approval-id' in result.stderr
    missing_raw = _cli(script_path, '--mode', 'provider', '--approval-id', 'approved',
                       '--provider-config', str(tmp_path / 'provider.json'))
    assert missing_raw.returncode == 2
    assert '--raw-out' in missing_raw.stderr
    missing = _cli(script_path, '--mode', 'provider', '--approval-id', 'approved',
                   '--provider-config', str(tmp_path / 'missing.json'),
                   '--raw-out', str(tmp_path / 'raw.json'))
    assert missing.returncode == 2


def test_provider_cli_keeps_reply_text_local_and_prints_sanitized_summary(
        script, monkeypatch, tmp_path):
    receipt = _receipt(script)
    receipt['validation'] = {'valid': True, 'errors': []}
    reply = receipt['runs'][0]['turns'][0]['replyText']
    baseline_reply = receipt['baselineRuns'][0]['turns'][0]['replyText']
    config_path = tmp_path / 'provider.json'
    config_path.write_text(json.dumps({'runtime': 'default'}), encoding='utf-8')
    raw_path = tmp_path / 'raw.json'
    monkeypatch.setattr(
        script, 'run_provider_benchmark',
        lambda provider_config, approval_id: (json.loads(json.dumps(receipt)), []))

    class Output:
        def __init__(self):
            self.buffer = io.BytesIO()

    output = Output()
    monkeypatch.setattr(script.sys, 'stdout', output)
    assert script.main([
        '--mode', 'provider', '--approval-id', 'approved',
        '--provider-config', str(config_path), '--raw-out', str(raw_path),
    ]) == 0
    raw = json.loads(raw_path.read_text(encoding='utf-8'))
    assert raw['runs'][0]['turns'][0]['replyText'] == reply
    stdout = output.buffer.getvalue().decode('utf-8')
    assert reply not in stdout
    assert baseline_reply not in stdout
    summary = json.loads(stdout)
    def has_reply_text(value):
        if isinstance(value, dict):
            return 'replyText' in value or any(has_reply_text(item) for item in value.values())
        if isinstance(value, list):
            return any(has_reply_text(item) for item in value)
        return False
    assert not has_reply_text(summary)
    assert 'validation' not in summary
    assert summary['rawValidation'] == {'valid': True, 'errors': []}
    assert summary['export'] == {
        'kind': 'sanitized',
        'omitted': ['replyText'],
        'rawReceiptSha256': 'sha256:' + script.sha256(raw_path.read_bytes()).hexdigest(),
    }
    assert 'provider_unexpected_field' in script.validate_receipt(summary)


def test_usage_validator_requires_exact_components_and_ordering(script):
    valid = {
        'requestCount': 1,
        'completedRequests': 1,
        'usageReportedRequests': 1,
        'promptTokens': 100,
        'completionTokens': 200,
        'totalTokens': 300,
    }
    assert script._usage_problem(valid) is None
    assert script._usage_problem({**valid, 'totalTokens': 999}) == 'total_mismatch'
    assert script._usage_problem({**valid, 'totalTokens': 299}) == 'total_mismatch'
    assert script._usage_problem({
        key: value for key, value in valid.items() if key != 'promptTokens'
    }) == 'missing_key'
    assert script._usage_problem({
        key: value for key, value in valid.items() if key != 'completionTokens'
    }) == 'missing_key'
    assert script._usage_problem({**valid, 'usageReportedRequests': 2}) == \
        'reported_exceeds_completed'
    assert script._usage_problem({
        **valid, 'completedRequests': 2, 'requestCount': 1}) == \
        'completed_exceeds_requests'
    assert script._usage_problem({**valid, 'totalTokens': True}) == \
        'invalid:totalTokens'
    assert script._usage_problem({**valid, 'cacheHitRate': float('nan')}) == \
        'invalid:cacheHitRate'
    assert script._usage_problem({
        **valid, 'cachedPromptTokens': 40, 'cacheMissPromptTokens': 60,
    }) is None
    assert script._usage_problem({
        **valid, 'cachedPromptTokens': 100, 'cacheMissPromptTokens': 100,
    }) == 'cache_components_mismatch'
    assert script._usage_problem({
        **valid, 'cachedPromptTokens': 120, 'cacheMissPromptTokens': 0,
    }) is None
    variables = _variables(script)
    runs = [_run(script, variables, index) for index in range(3)]
    runs[0]['turns'][0]['usage']['totalTokens'] = 999
    runs[0]['usage']['turns'][0]['usage']['totalTokens'] = 999
    errors = script.validate_receipt(_receipt(script, runs=runs))
    assert 'run:1:usage_total_mismatch' in errors
    assert 'run:1:quality_failed' in errors


def test_preflight_and_validation_reject_nonfinite_pricing(script):
    config = {
        'modelConfig': {
            'url': 'http://127.0.0.1/v1',
            'modelId': 'fixture-model',
            'contextWindowTokens': 100000,
            'outputReserveTokens': 0,
        },
        'pricing': {'inputPerMillion': float('nan'), 'outputPerMillion': 2.0},
        'compaction': {'mode': 'local'},
        'harness': 'fixture-harness',
    }
    assert 'pricing_invalid:inputPerMillion' in script._preflight_provider(
        config, 'approved-run')
    config['pricing'] = {'inputPerMillion': 1.0, 'outputPerMillion': float('inf')}
    assert 'pricing_invalid:outputPerMillion' in script._preflight_provider(
        config, 'approved-run')
    variables = _variables(script)
    receipt = _receipt(script, variables=variables)
    receipt['variables']['pricing']['inputPerMillion'] = float('nan')
    errors = script.validate_receipt(receipt)
    assert 'variables_mismatch:pricing:inputPerMillion' in errors


def test_validation_rejects_deterministic_schema_and_claim_tampering(script, monkeypatch):
    monkeypatch.setattr(script, '_git_state', lambda: ('e' * 40, False))
    base = script.deterministic_receipt()
    assert script.validate_receipt(base) == []

    def mutate(mutator):
        changed = json.loads(json.dumps(base))
        mutator(changed)
        changed['determinism']['digest'] = script._json_digest(
            script._deterministic_base(changed))
        return script.validate_receipt(changed)

    assert mutate(
        lambda item: item['task']['checks'].__setitem__('userVetoPreserved', False))
    assert mutate(lambda item: item['task'].__setitem__('completionRate', True))
    assert mutate(lambda item: item['task'].__setitem__('completedTurns', 1))
    assert mutate(lambda item: item['cacheRebuildCost'].__setitem__(
        'cacheCostOmittedWithoutUsage', False))
    assert mutate(lambda item: item['occupancy']['firstTriggered'].__setitem__(
        'selectedTokens', True))
    assert mutate(lambda item: item.__setitem__('trace', 'raw trace payload'))
    assert mutate(lambda item: item['turnMetrics'][0].__setitem__('raw_trace', 'x'))
    assert mutate(lambda item: item['determinism'].__setitem__('runs', 3.0))

    def later_first_trigger(changed):
        metrics = changed['turnMetrics']
        triggered = [index for index, metric in enumerate(metrics)
                     if metric.get('compactionTriggered') is True]
        assert len(triggered) >= 2
        target = triggered[1]
        changed['occupancy']['firstTriggered'] = json.loads(
            json.dumps(metrics[target]))
        changed['occupancy']['beforeTrigger'] = json.loads(
            json.dumps(metrics[target - 1]))

    assert mutate(later_first_trigger)


def test_validation_rejects_compaction_variable_and_raw_trace_schema_tampering(script):
    variables = _variables(script)
    receipt = _receipt(script, variables=variables)
    receipt['variables']['compaction']['mode'] = 'off'
    receipt['variables']['compaction']['requestedMode'] = 'off'
    for run in receipt['runs']:
        run['variables'] = json.loads(json.dumps(receipt['variables']))
    errors = script.validate_receipt(receipt)
    assert 'variables_mismatch:compaction:mode' in errors
    assert 'variables_mismatch:compaction:requestedMode' in errors

    contradictory = _variables(script)
    contradictory['compaction']['mode'] = 'native'
    contradictory['compaction']['requestedMode'] = 'local'
    assert script._provider_compaction_variables_errors(
        contradictory['compaction'], active=True) == [
            'variables_mismatch:compaction:requestedMode']
    contradictory['compaction']['mode'] = 'local'
    contradictory['compaction']['requestedMode'] = 'native'
    assert script._provider_compaction_variables_errors(
        contradictory['compaction'], active=True) == [
            'variables_mismatch:compaction:requestedMode']

    for key, value in (
        ('windowKnown', False),
        ('outputReserveKnown', False),
        ('failClosedReason', 'context_window_unknown'),
        ('windowSource', 'none'),
        ('keepTokens', 999999999),
        ('bogus', True),
    ):
        changed = _receipt(script)
        changed['variables']['compaction'][key] = value
        changed['baselineVariables'] = json.loads(json.dumps(changed['variables']))
        changed['baselineVariables']['compaction']['mode'] = 'off'
        changed['baselineVariables']['compaction']['requestedMode'] = 'off'
        for run in changed['runs']:
            run['variables'] = json.loads(json.dumps(changed['variables']))
        for run in changed['baselineRuns']:
            run['variables'] = json.loads(json.dumps(changed['baselineVariables']))
        assert script.validate_receipt(changed)

    for key in ('trace', 'tracePayload', 'trace_payload'):
        changed = _receipt(script)
        changed[key] = 'raw trace payload'
        assert 'raw_trace_embedded' in script.validate_receipt(changed)
        changed = _receipt(script)
        changed['runs'][0][key] = 'raw trace payload'
        assert 'run:1:raw_trace_embedded' in script.validate_receipt(changed)
    changed = _receipt(script)
    changed['runs'][0]['payload'] = 'unknown payload field'
    assert 'run:1:schema_invalid' in script.validate_receipt(changed)
    changed = _receipt(script)
    changed['runs'][0]['compaction']['events'][0]['payload'] = 'RAW PROVIDER TRACE'
    assert 'run:1:compaction_events_invalid' in script.validate_receipt(changed)
    changed = _receipt(script)
    changed['runs'][0]['compaction']['events'][0]['evidence'] = {
        'raw': 'RAW PROVIDER TRACE'}
    assert 'run:1:compaction_events_invalid' in script.validate_receipt(changed)
    changed = _receipt(script)
    changed['cost']['totalUsd'] = float('nan')
    assert 'cost_total_missing' in script.validate_receipt(changed)
