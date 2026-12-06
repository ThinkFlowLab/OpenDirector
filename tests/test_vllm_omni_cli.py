"""Exercise the installed CLI adapter against the shared deployment implementation."""
from importlib.metadata import version
import json
import re
import sys

import pytest
from typer.testing import CliRunner

from opendirector import cli
from tools import vllm_omni
from tools.vllm_omni import verify


@pytest.fixture(autouse=True)
def source_mapping(monkeypatch):
    monkeypatch.setitem(sys.modules, 'opendirector.vllm_omni', vllm_omni)


def test_cli_help_discovers_operations_and_options():
    runner = CliRunner()
    versions = ', '.join(f'{name}={version(name)}' for name in ('typer', 'rich', 'click'))
    # Rich can style the two hyphens separately under GitHub Actions.
    ansi = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
    for command, words in [([], ['vllm-omni']), (['vllm-omni'], ['deploy', 'verify']),
                           (['vllm-omni', 'deploy'], ['doctor', 'plan', 'download', '--root', '--gpu', 'qwen3-tts-06b']),
                           (['vllm-omni', 'verify'], ['--infer', '--audio-file', '--expected-text'])]:
        argv = [*command, '--help']
        result = runner.invoke(cli.app, argv, color=False)
        stdout, stderr = (ansi.sub('', stream) for stream in (result.stdout, result.stderr))
        diagnostics = (f'opendirector {" ".join(argv)} (exit {result.exit_code}; {versions})\n'
                       f'stdout:\n{stdout}\nstderr:\n{stderr}')
        assert result.exit_code == 0, diagnostics
        missing = [word for word in words if word not in stdout]
        assert not missing, f'Missing help entries: {missing}\n{diagnostics}'


@pytest.mark.parametrize('profile', ['zimage-bf16', 'qwen3-tts-06b', 'qwen3-asr-06b'])
def test_deploy_status_loads_each_profile_without_creating_root(tmp_path, profile):
    root = tmp_path / 'absent'
    result = CliRunner().invoke(cli.app, ['vllm-omni', 'deploy', '--root', str(root),
                                        '--profile', profile, 'status'])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)['status'] == 'stopped'
    assert not root.exists()


def test_cli_preserves_structured_failure_and_verification_options(tmp_path, monkeypatch):
    runner = CliRunner()
    result = runner.invoke(cli.app, ['vllm-omni', 'deploy', '--root', str(tmp_path),
                                     '--profile', 'missing', 'status'])
    assert result.exit_code == 1
    assert json.loads(result.output)['code'] == 'unknown_profile'
    calls = []
    monkeypatch.setattr(verify, 'verify', lambda *args, **kwargs: calls.append((args, kwargs)) or {'status': 'ok'})
    result = runner.invoke(cli.app, ['vllm-omni', 'verify', '--root', str(tmp_path),
        '--profile', 'qwen3-asr-06b', '--url', 'http://localhost:8093/v1', '--infer',
        '--audio-file', str(tmp_path / 'speech.wav'), '--expected-text=-Hello world', '--timeout', '30'])
    assert result.exit_code == 0, result.output
    args, kwargs = calls[0]
    assert args[1]['id'] == 'qwen3-asr-06b'
    assert kwargs == dict(infer=True, url='http://localhost:8093/v1', timeout=30,
                          audio_file=tmp_path / 'speech.wav', expected_text='-Hello world')
