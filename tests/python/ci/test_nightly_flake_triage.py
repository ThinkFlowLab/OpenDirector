import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest
import yaml


pytestmark = [pytest.mark.cpu, pytest.mark.ready]
ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / '.github/workflows/nightly.yml'
SCRIPT = ROOT / 'scripts/nightly/flake_triage.py'


def load_jobs():
    return yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))['jobs']


def load_triage():
    spec = importlib.util.spec_from_file_location('flake_triage', SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def named_step(job, name):
    for step in job['steps']:
        if step.get('name') == name:
            return step
    raise AssertionError(f'step not found: {name}')


def write_markers(directory, values):
    directory.mkdir(parents=True, exist_ok=True)
    for name, value in values.items():
        (directory / name).write_text(f'{value}\n', encoding='utf-8')


def run_script(tmp_path, *, suite_outcome='success', rerun_outcome='skipped',
               watchlist_outcome='success', failed_tests=(), watchlist_lines=(),
               markers=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    timings_dir = tmp_path / 'timing'
    timings_dir.mkdir(exist_ok=True)
    if markers:
        write_markers(timings_dir, markers)
    failed_file = tmp_path / 'failed-tests.txt'
    if failed_tests:
        failed_file.write_text('\n'.join(failed_tests) + '\n', encoding='utf-8')
    watchlist_file = tmp_path / 'watchlist-results.txt'
    if watchlist_lines:
        watchlist_file.write_text('\n'.join(watchlist_lines) + '\n', encoding='utf-8')
    output = tmp_path / 'flake-report.json'
    summary = tmp_path / 'summary.md'
    github_output = tmp_path / 'github-output.txt'
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            '--suite-outcome', suite_outcome,
            '--rerun-outcome', rerun_outcome,
            '--watchlist-outcome', watchlist_outcome,
            '--failed-tests', str(failed_file),
            '--watchlist-results', str(watchlist_file),
            '--timings-dir', str(timings_dir),
            '--sha', 'a' * 40,
            '--run-id', '123',
            '--output', str(output),
            '--summary', str(summary),
            '--github-output', str(github_output),
        ],
        cwd=ROOT,
        env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
        capture_output=True,
        text=True,
        encoding='utf-8',
        timeout=10,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(output.read_text(encoding='utf-8')), summary.read_text(encoding='utf-8'), github_output.read_text(encoding='utf-8')


def test_nightly_triage_budget_bounds_suite_and_always_publishes_report():
    job = load_jobs()['pytest-flake-triage']
    assert job['timeout-minutes'] >= 60
    suite = named_step(job, 'Full Python suite')
    collect = named_step(job, 'Collect failed test ids')
    rerun = named_step(job, 'Rerun failed subset once')
    watchlist = named_step(job, 'Probe flaky watchlist')
    classify = named_step(job, 'Classify outcome and write flake report')
    upload = named_step(job, 'Upload flake report')

    assert suite['timeout-minutes'] < job['timeout-minutes']
    bounded = sum(step['timeout-minutes'] for step in (suite, collect, rerun, watchlist))
    assert bounded <= job['timeout-minutes'] - 5
    assert 'timeout ' in suite['run'] and '39m' in suite['run']
    assert 'suite-start' in suite['run'] and 'suite-exit' in suite['run']
    assert '[ "$status" -eq 124 ]' in suite['run']
    assert '[ "$status" -eq 137 ]' in suite['run']
    assert collect['if'] == "steps.suite.outcome == 'failure' && steps.suite.outputs.timed_out != 'true'"
    assert rerun['if'] == "steps.suite.outcome == 'failure' && steps.suite.outputs.timed_out != 'true'"
    assert '--lf --last-failed-no-failures=none' in collect['run']
    assert '--lf --last-failed-no-failures=none' in rerun['run']
    assert classify['if'] == 'always()'
    assert upload['if'] == 'always()'
    assert upload['with'] == {
        'name': 'flake-report',
        'path': 'flake-report.json',
    }
    assert 'scripts/nightly/flake_triage.py' in classify['run']
    assert '--timings-dir' in classify['run']
    assert '--output flake-report.json' in classify['run']


@pytest.mark.parametrize(('suite_outcome', 'rerun_outcome', 'classification', 'rerun'), [
    ('success', 'skipped', 'pass', 'not-needed'),
    ('failure', 'success', 'flaky', 'pass'),
    ('failure', 'failure', 'fail', 'failure'),
    ('failure', 'timed_out', 'fail', 'timed_out'),
    ('timed_out', 'success', 'fail', 'not-needed'),
    ('cancelled', 'skipped', 'fail', 'not-needed'),
    ('skipped', 'skipped', 'skipped', 'not-needed'),
])
def test_classification_distinguishes_pass_flaky_failure_and_timeout(
        suite_outcome, rerun_outcome, classification, rerun):
    assert load_triage().classify(suite_outcome, rerun_outcome) == (classification, rerun)


def test_pass_path_report_keeps_existing_fields_and_records_phase_timings(tmp_path):
    now = time.time()
    base = now - 100
    markers = {
        'job-start': base,
        'suite-start': base + 10,
        'watchlist-start': base + 50,
        'watchlist-end': base + 55,
    }
    data, summary, github_output = run_script(
        tmp_path,
        markers=markers,
        watchlist_lines=('run1=pass', 'run2=pass', 'run3=pass'),
    )
    assert data['sha'] == 'a' * 40
    assert data['runId'] == 123
    assert data['classification'] == 'pass'
    assert data['rerun'] == 'not-needed'
    assert data['watchlist'] == 'run1=pass run2=pass run3=pass'
    assert data['failedTests'] == []
    assert data['suiteOutcome'] == 'success'
    timings = data['timings']
    assert timings['setupSeconds'] == pytest.approx(10.0)
    assert timings['suiteSeconds'] == pytest.approx(40.0)
    assert timings['collectSeconds'] == 0.0
    assert timings['rerunSeconds'] == 0.0
    assert timings['watchlistSeconds'] == pytest.approx(5.0)
    assert timings['reportingSeconds'] >= 0.0
    assert timings['totalSeconds'] >= 95.0
    assert 'Classification: **pass**' in summary
    assert 'setup=10.00' in summary and 'suite=40.00' in summary
    assert 'collect=0.00' in summary and 'rerun=0.00' in summary
    assert 'watchlist=5.00' in summary and 'reporting=' in summary and 'total=' in summary
    assert github_output.strip() == 'classification=pass'


def test_failed_subset_rerun_pass_is_flaky_and_lists_failed_tests(tmp_path):
    now = time.time()
    base = now - 200
    markers = {
        'job-start': base,
        'suite-start': base + 10,
        'collect-start': base + 60,
        'rerun-start': base + 65,
        'watchlist-start': base + 80,
        'watchlist-end': base + 83,
    }
    data, summary, github_output = run_script(
        tmp_path,
        suite_outcome='failure',
        rerun_outcome='success',
        failed_tests=('tests/a.py::test_a', 'tests/b.py::test_b[fail]'),
        watchlist_lines=('run1=pass', 'run2=fail', 'run3=pass'),
        markers=markers,
    )
    assert data['classification'] == 'flaky'
    assert data['rerun'] == 'pass'
    assert data['failedTests'] == ['tests/a.py::test_a', 'tests/b.py::test_b[fail]']
    assert data['watchlist'] == 'run1=pass run2=fail run3=pass'
    timings = data['timings']
    assert timings['setupSeconds'] == pytest.approx(10.0)
    assert timings['suiteSeconds'] == pytest.approx(50.0)
    assert timings['collectSeconds'] == pytest.approx(5.0)
    assert timings['rerunSeconds'] == pytest.approx(15.0)
    assert timings['watchlistSeconds'] == pytest.approx(3.0)
    assert 'Classification: **flaky**' in summary
    assert 'tests/a.py::test_a' in summary and 'tests/b.py::test_b[fail]' in summary
    assert github_output.strip() == 'classification=flaky'


def test_failed_subset_rerun_failure_stays_real_failure(tmp_path):
    data, summary, github_output = run_script(
        tmp_path,
        suite_outcome='failure',
        rerun_outcome='failure',
        failed_tests=('tests/a.py::test_real',),
        watchlist_lines=('run1=pass', 'run2=pass', 'run3=pass'),
    )
    assert data['classification'] == 'fail'
    assert data['rerun'] == 'failure'
    assert data['failedTests'] == ['tests/a.py::test_real']
    assert 'Classification: **fail**' in summary
    assert github_output.strip() == 'classification=fail'


@pytest.mark.parametrize('exit_code', ['124', '137'])
def test_suite_timeout_writes_terminal_failure_without_collecting(tmp_path, exit_code):
    now = time.time()
    base = now - 100
    markers = {
        'job-start': base,
        'suite-start': base + 10,
        'watchlist-start': base + 50,
        'watchlist-end': base + 55,
        'suite-exit': exit_code,
    }
    data, summary, github_output = run_script(
        tmp_path,
        suite_outcome='failure',
        rerun_outcome='success',
        watchlist_lines=('run1=pass', 'run2=pass', 'run3=pass'),
        markers=markers,
    )
    assert data['classification'] == 'fail'
    assert data['rerun'] == 'not-needed'
    assert data['suiteOutcome'] == 'timed_out'
    assert data['failedTests'] == []
    assert data['timings']['suiteSeconds'] == pytest.approx(40.0)
    assert data['timings']['collectSeconds'] == 0.0
    assert 'Classification: **fail**' in summary
    assert github_output.strip() == 'classification=fail'


def test_last_failed_none_does_not_select_tests_without_a_cache(tmp_path):
    def run_collect(directory, *extra):
        directory.mkdir()
        (directory / 'test_sample.py').write_text('def test_one():\n    pass\n', encoding='utf-8')
        return subprocess.run(
            [sys.executable, '-m', 'pytest', '--noconftest', '-q', *extra],
            cwd=directory,
            env={
                **os.environ,
                'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1',
                'PYTEST_ADDOPTS': '',
                'PYTHONIOENCODING': 'utf-8',
            },
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=30,
        )

    default = run_collect(tmp_path / 'default', '--lf', '--collect-only')
    assert default.returncode == 0, default.stdout + default.stderr
    assert 'test_sample.py::test_one' in default.stdout

    none = run_collect(
        tmp_path / 'none', '--lf', '--last-failed-no-failures=none', '--collect-only')
    assert none.returncode == 5, none.stdout + none.stderr
    assert 'test_sample.py::test_one' not in none.stdout


def test_watchlist_absent_and_timeout_report_terminal_values(tmp_path):
    data, _, _ = run_script(
        tmp_path / 'absent',
        watchlist_lines=('absent',),
    )
    assert data['watchlist'] == 'absent'

    now = time.time()
    base = now - 60
    data, _, _ = run_script(
        tmp_path / 'partial',
        watchlist_outcome='timed_out',
        watchlist_lines=('run1=pass', 'run2=fail'),
        markers={
            'job-start': base,
            'suite-start': base + 1,
            'watchlist-start': base + 40,
        },
    )
    assert data['watchlist'] == 'run1=pass run2=fail incomplete'
    assert data['timings']['watchlistSeconds'] >= 0.0
    assert math.isfinite(data['timings']['totalSeconds'])
