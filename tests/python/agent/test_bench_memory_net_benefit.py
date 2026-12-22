import copy
import importlib.util
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    'bench_memory_net_benefit', ROOT / 'scripts' / 'bench_memory_net_benefit.py')
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def test_calibration_runs_off_and_auto_on_same_fixture_and_writes_raw(tmp_path, capsys):
    raw_path = tmp_path / 'raw.json'
    out = bench.main(['--runs', '2', '--raw-out', str(raw_path), '--json'])
    assert out == 0
    raw = json.loads(raw_path.read_text(encoding='utf-8'))
    printed = json.loads(capsys.readouterr().out)
    assert printed['summary'] == raw['summary']
    assert raw['rawResultPath'] == str(raw_path.resolve())
    assert raw['headCommit']
    assert raw['environment']['switches'] == {
        'off': {'OPENDIRECTOR_MEMORY': 'off'},
        'auto': {'OPENDIRECTOR_MEMORY': 'auto'},
    }
    assert raw['fixture']['providerCalls'] == 0
    assert raw['fixture']['hotPathExtraModelCalls'] == 0
    assert raw['measurement']['measured']
    assert raw['measurement']['estimated'] == []
    summary = raw['summary']
    assert summary['samples'] == {'runs': 2, 'turnsPerMode': 8, 'totalTurns': 16}
    off = summary['modes']['off']
    auto = summary['modes']['auto']
    for mode in (off, auto):
        assert mode['samples'] == {'runs': 2, 'turns': 8}
        assert mode['modelCalls'] == 8
        assert mode['extraModelCalls'] == 0
        assert mode['turnLatencyMs']['count'] == 8
        assert mode['turnLatencyMs']['median'] > 0
        assert len(mode['inputBytes']['perTurn']) == 8
        assert len(mode['outputBytes']['perTurn']) == 8
        assert len(mode['memoryEnvelopeBytes']['perTurn']) == 8
    assert off['memoryEnvelopeBytes']['total'] == 0
    assert off['memoryEnvelopeBytes']['auditTurns'] == 0
    assert off['memoryEnvelopeBytes']['injectedTurns'] == 0
    assert auto['memoryEnvelopeBytes']['total'] > 0
    assert auto['memoryEnvelopeBytes']['auditTurns'] == 8
    assert auto['memoryEnvelopeBytes']['injectedTurns'] == 8
    assert auto['inputBytes']['total'] > off['inputBytes']['total']
    assert off['repeatedToolCalls'] > auto['repeatedToolCalls']
    assert off['repeatedObservationCalls'] > auto['repeatedObservationCalls']
    assert auto['repeatedObservationCalls'] == 0
    assert off['failedTurns'] > auto['failedTurns']
    assert auto['failedTurns'] == 0
    assert off['userCorrectionTurns'] == auto['userCorrectionTurns'] == 2
    assert off['correctionOrFailedTurns'] > auto['correctionOrFailedTurns']
    assert summary['deltaAutoMinusOff']['repeatedToolCalls'] < 0
    assert summary['deltaAutoMinusOff']['repeatedObservationCalls'] < 0
    assert len(raw['runs']) == 2
    for key in ('inputBytes', 'outputBytes', 'memoryEnvelopeBytes', 'toolCalls',
                'repeatedToolCalls', 'repeatedObservationCalls', 'failedTurns'):
        assert raw['runs'][0]['off'][key] == raw['runs'][1]['off'][key]
        assert raw['runs'][0]['auto'][key] == raw['runs'][1]['auto'][key]


def test_calibration_restores_memory_environment(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENDIRECTOR_MEMORY', 'shadow')
    bench.run_calibration(runs=1)
    assert os.environ['OPENDIRECTOR_MEMORY'] == 'shadow'
    monkeypatch.delenv('OPENDIRECTOR_MEMORY')
    bench.run_calibration(runs=1)
    assert 'OPENDIRECTOR_MEMORY' not in os.environ


def test_aggregate_rejects_repeat_mismatch():
    report = bench.run_calibration(runs=1)
    off = copy.deepcopy(report['runs'][0]['off'])
    changed = copy.deepcopy(off)
    changed['inputBytes'] += 1
    with pytest.raises(AssertionError, match='repeat mismatch'):
        bench._aggregate([off, changed], 'off')
