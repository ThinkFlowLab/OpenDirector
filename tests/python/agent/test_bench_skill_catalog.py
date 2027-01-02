import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[3]


def test_admission_benchmark_records_snapshot_without_subprocess():
    completed = subprocess.run(
        [sys.executable, str(ROOT / 'scripts/bench_skill_catalog.py'),
         '--source', str(ROOT), '--skills', '3', '--padded', '1',
         '--warmup', '0', '--runs', '1', '--admission',
         '--require-no-subprocess', '--json'],
        capture_output=True, text=True, timeout=120, check=False)
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    admission = result['admission']
    assert admission['runs'] == 1
    assert admission['subprocesses'] == 0
    assert admission['subprocessArgv'] == []
    assert admission['maxScansPerTurn'] <= 6
    assert admission['snapshot']['manifests'] == 1
    assert admission['snapshot']['manifest']['schemaVersion'] == 2
    assert admission['snapshot']['manifest']['skillCount'] >= 3
    assert admission['snapshot']['blobs'] >= 3

def test_admission_benchmark_uses_loopback_stream_and_detects_reply_delay():
    completed = subprocess.run(
        [sys.executable, str(ROOT / 'scripts/bench_skill_catalog.py'),
         '--source', str(ROOT), '--skills', '3', '--padded', '1',
         '--warmup', '0', '--runs', '1', '--admission',
         '--require-no-subprocess', '--first-reply-delay-ms', '200', '--json'],
        capture_output=True, text=True, timeout=180, check=False)
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    assert result['firstReplyDelayMs'] == 200.0
    run = result['admission']['measuredRuns'][0]
    assert run['firstReplyMs'] - run['acceptedMs'] >= 150
    assert run['totalMs'] - run['acceptedMs'] >= 150
