"""Exercise the production module entry, including its runtime ownership boundary."""
import json
import sys
from opendirector_connection.control import HostControl
from opendirector_connection.launcher import desktop_launcher
from opendirector_cli.client import LocalClient


def test_normal_host_entry_constructs_one_runtime_and_serves_until_stopped(tmp_path):
    marker = tmp_path / 'runtime-count.jsonl'
    wrapper = tmp_path / 'entry.py'
    wrapper.write_text('''import runpy
from pathlib import Path
import opendirector_local.bootstrap as bootstrap
original = bootstrap.create_runtime
def observed(*args, **kwargs):
    runtime = original(*args, **kwargs)
    with Path(%r).open('a') as out:out.write('created\\n')
    return runtime
bootstrap.create_runtime = observed
runpy.run_module('opendirector_local', run_name='__main__')
''' % str(marker))
    class Launcher(type(desktop_launcher())):
        def spawn(self, arguments, directory):
            return super().spawn([sys.executable, str(wrapper), *arguments[3:]], directory)
    control = HostControl(launcher=Launcher())
    try:
        assert control.start(timeout=30)['state'] == 'ready'
        assert marker.read_text().splitlines() == ['created']
        client = LocalClient()
        first = client.enter_workspace()['state']
        assert first['project']['name'] == '未命名画布'
        assert control.start(timeout=5)['reused']
        assert marker.read_text().splitlines() == ['created']
    finally:control.stop(timeout=20)
    assert marker.read_text().splitlines() == ['created']


def test_check_entry_builds_once_without_starting_host(monkeypatch, capsys):
    from types import SimpleNamespace
    from opendirector_local import __main__ as entry
    calls = []
    def create():
        calls.append('created')
        return SimpleNamespace(health=lambda: {'status': 'ready'}, capabilities=SimpleNamespace(describe=lambda: {'commands': []}))
    def serve(**kwargs):raise AssertionError('Composition check must not start a host')
    monkeypatch.setattr(entry, 'create_runtime', create)
    monkeypatch.setattr(entry, 'run_host', serve)
    monkeypatch.setattr(sys, 'argv', ['opendirector-local', '--check'])
    assert entry.main() == 0 and calls == ['created']
    assert json.loads(capsys.readouterr().out)['health']['status'] == 'ready'
