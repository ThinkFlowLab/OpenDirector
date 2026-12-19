"""Atomic metadata publication under readers and Windows sharing conflicts."""
from concurrent.futures import ThreadPoolExecutor
import errno
import json
import os
import stat
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest

from opendirector.infrastructure import local_projects as local
from project_paths import project_dir
from opendirector.domain.projects import ProjectError
from opendirector.domain.creation.commands import parse_command
from opendirector.infrastructure.creation_projects import CreationProjects


pytestmark = pytest.mark.cpu


def test_atomic_json_publication_preserves_open_reader_and_publishes_after_close(tmp_path, monkeypatch):
    path = tmp_path / 'state.json'
    before, after = {'revision': 1}, {'revision': 2, 'text': '中文'}
    local.write_json(path, before)
    original = os.replace
    attempted, blocked = Event(), Event()
    def replacing(source, target):
        attempted.set()
        try:
            return original(source, target)
        except PermissionError as error:
            assert os.name == 'nt' and error.winerror in {5, 32, 33}
            blocked.set()
            raise
    monkeypatch.setattr(local.os, 'replace', replacing)
    with ThreadPoolExecutor(max_workers=1) as pool:
        reader = path.open('rb')
        try:
            published = pool.submit(local.write_json, path, after)
            assert attempted.wait(3)
            if os.name == 'nt':
                assert blocked.wait(3), 'Real Windows reader must exercise sharing failure'
                assert not published.done()
                assert json.loads(path.read_text()) == before
            assert json.load(reader) == before
        finally:
            reader.close()
        published.result(timeout=3)
    assert local.read_json(path) == after
    assert list(tmp_path.glob('.opendirector-*.tmp')) == []


@pytest.mark.parametrize('winerror', [5, 32, 33, 2, 112])
def test_atomic_json_persistent_and_unrelated_errors_keep_old_bytes(tmp_path, monkeypatch, winerror):
    path = tmp_path / 'state.json'
    local.write_json(path, {'revision': 1})
    original = path.read_bytes()
    failure = OSError(errno.EACCES, 'blocked')
    failure.winerror = winerror
    calls, delays = [], []
    clock = [0.0]
    def replacing(*args):
        calls.append(args)
        raise failure
    def sleeping(seconds):
        delays.append(seconds)
        clock[0] += seconds
    proxy = SimpleNamespace(**{name: getattr(os, name) for name in dir(os) if not name.startswith('__')})
    proxy.name, proxy.replace = 'nt', replacing
    monkeypatch.setattr(local, 'os', proxy)
    monkeypatch.setattr(local, 'time', SimpleNamespace(monotonic=lambda: clock[0], sleep=sleeping))
    with pytest.raises(OSError) as caught:
        local.write_json(path, {'revision': 2})
    assert caught.value is failure
    assert path.read_bytes() == original
    assert list(tmp_path.glob('.opendirector-*.tmp')) == []
    if winerror in {5, 32, 33}:
        assert len(calls) > 1 and 0 < sum(delays) <= 1
    else:
        assert len(calls) == 1 and delays == []


def test_atomic_json_rechecks_link_rejection_before_retry(tmp_path, monkeypatch):
    path = tmp_path / 'state.json'
    local.write_json(path, {'revision': 1})
    original = path.read_bytes()
    state = dict(link=False, attempts=0)
    is_symlink = type(path).is_symlink
    monkeypatch.setattr(type(path), 'is_symlink',
        lambda entry: state['link'] if local._json_path(entry) == local._json_path(path) else is_symlink(entry))
    failure = PermissionError(errno.EACCES, 'reader holds target')
    failure.winerror = 5
    def replacing(*args):
        state['attempts'] += 1
        raise failure
    def sleeping(seconds):
        state['link'] = True
    proxy = SimpleNamespace(**{name: getattr(os, name) for name in dir(os) if not name.startswith('__')})
    proxy.name, proxy.replace = 'nt', replacing
    monkeypatch.setattr(local, 'os', proxy)
    monkeypatch.setattr(local, 'time', SimpleNamespace(monotonic=lambda: 0.0, sleep=sleeping))
    with pytest.raises(ProjectError, match='不能覆盖符号链接'):
        local.write_json(path, {'revision': 2})
    assert state['attempts'] == 1
    assert path.read_bytes() == original
    assert list(tmp_path.glob('.opendirector-*.tmp')) == []


def test_project_commit_and_reopen_with_metadata_path_beyond_max_path(tmp_path, monkeypatch):
    # The project directory itself fits MAX_PATH; immutable commit paths do not.
    repository = tmp_path / ('p' * max(1, 140 - len(str(tmp_path.resolve()))))
    store = CreationProjects(local.LocalProjects(repository))
    targets = []
    original = os.replace
    def replacing(source, target):
        targets.append(str(target).removeprefix('\\\\?\\'))
        return original(source, target)
    monkeypatch.setattr(local.os, 'replace', replacing)
    command = parse_command(dict(type='project.create', projectId=uuid4(), commandId=uuid4(),
        payload={'name': '中文 metadata'}))
    assert store.execute(command).status == 'applied'
    directory = project_dir(store.local, command.projectId)
    commit = directory / 'commits' / (str(command.commandId) + '.json')
    assert any(len(target) > 260 for target in targets)
    assert local.read_json(commit)['command']['commandId'] == str(command.commandId)
    restarted = CreationProjects(local.LocalProjects(repository))
    assert restarted.snapshot(command.projectId).project.name == '中文 metadata'
    assert list(directory.rglob('.opendirector-*.tmp')) == []


def test_long_metadata_read_and_replace_use_the_same_checked_path(tmp_path):
    directory = tmp_path / ('d' * 80) / ('n' * 80)
    type(directory)(local._json_path(directory)).mkdir(parents=True)
    path = directory / ('s' * 80 + '.json')
    assert len(str(path)) > 260
    local.write_json(path, {'revision': 1, 'text': '中文'})
    assert local.read_json(path) == {'revision': 1, 'text': '中文'}
    local.write_json(path, {'revision': 2})
    assert local.read_json(path) == {'revision': 2}
    assert list(type(directory)(local._json_path(directory)).glob('.opendirector-*.tmp')) == []


def test_project_internal_child_names_cannot_leave_the_directory(tmp_path):
    # File names arrive from requests: a separator, a parent reference or a link
    # must not hand back anything that resolves to a sibling of the directory.
    assert local.child(tmp_path, 'state.json') == tmp_path / 'state.json'
    for name in ('../sibling.json', 'nested/state.json', '..', '.', ''):
        with pytest.raises(ProjectError):
            local.child(tmp_path, name)
    try:
        (tmp_path / 'link').symlink_to(tmp_path.parent / 'outside.json')
    except OSError:
        pytest.skip('the platform does not create symbolic links for this user')
    with pytest.raises(ProjectError):
        local.child(tmp_path, 'link')


@pytest.fixture
def clock(monkeypatch):
    delays = []
    monkeypatch.setattr(local, 'time', SimpleNamespace(
        monotonic=lambda: sum(delays), sleep=delays.append))
    return delays


def fail_reads(monkeypatch, error, count):
    original = Path.read_text
    attempts = []

    def read(path, *args, **kwargs):
        attempts.append(path)
        if count is None or len(attempts) <= count:
            raise error
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', read)
    return attempts


@pytest.mark.parametrize('failures', [1, 3])
def test_windows_json_read_recovers_from_transient_denial(tmp_path, monkeypatch, clock, failures):
    path = tmp_path / 'state.json'
    path.write_text('{"revision": 7}', encoding='utf-8')
    monkeypatch.setattr(local, 'os', SimpleNamespace(name='nt', path=os.path))
    attempts = fail_reads(monkeypatch, PermissionError(13, 'File busy'), failures)

    assert local.read_json(path) == {'revision': 7}
    assert len(attempts) == failures + 1
    assert clock == [0.01] * failures
    assert path.read_bytes() == b'{"revision": 7}'


def test_windows_json_read_reports_persistent_denial_within_deadline(tmp_path, monkeypatch, clock):
    monkeypatch.setattr(local, 'os', SimpleNamespace(name='nt', path=os.path))
    error = PermissionError(13, 'Permission denied')
    attempts = fail_reads(monkeypatch, error, None)

    with pytest.raises(PermissionError) as caught:
        local.read_json(tmp_path / 'state.json')

    assert caught.value is error
    assert len(attempts) > 1
    assert sum(clock) == pytest.approx(0.5)
    assert all(0 < delay <= 0.01 for delay in clock)


@pytest.mark.parametrize('error', [FileNotFoundError(2, 'Missing'), OSError(5, 'I/O error')])
def test_windows_json_read_preserves_other_io_errors(tmp_path, monkeypatch, clock, error):
    monkeypatch.setattr(local, 'os', SimpleNamespace(name='nt', path=os.path))
    attempts = fail_reads(monkeypatch, error, None)
    with pytest.raises(type(error)) as caught:
        local.read_json(tmp_path / 'state.json')
    assert caught.value is error
    assert len(attempts) == 1
    assert clock == []


def test_posix_json_read_does_not_retry_permission_denial(tmp_path, monkeypatch, clock):
    monkeypatch.setattr(local, 'os', SimpleNamespace(name='posix', path=os.path))
    attempts = fail_reads(monkeypatch, PermissionError(13, 'Permission denied'), None)
    with pytest.raises(PermissionError):
        local.read_json(tmp_path / 'state.json')
    assert len(attempts) == 1
    assert clock == []


def test_windows_json_read_rechecks_link_after_transient_denial(tmp_path, monkeypatch, clock):
    monkeypatch.setattr(local, 'os', SimpleNamespace(name='nt', path=os.path))
    attempts = fail_reads(monkeypatch, PermissionError(13, 'File busy'), None)
    monkeypatch.setattr(Path, 'is_symlink', lambda path: bool(attempts))
    with pytest.raises(ProjectError, match='符号链接'):
        local.read_json(tmp_path / 'state.json')
    assert len(attempts) == 1
    assert clock == [0.01]


def test_windows_json_read_preserves_invalid_json(tmp_path, monkeypatch, clock):
    path = tmp_path / 'state.json'
    path.write_text('{broken', encoding='utf-8')
    monkeypatch.setattr(local, 'os', SimpleNamespace(name='nt', path=os.path))
    with pytest.raises(json.JSONDecodeError):
        local.read_json(path)
    assert clock == []
    assert path.read_bytes() == b'{broken'


def test_json_reads_during_atomic_replacement_keep_complete_records(tmp_path):
    path = tmp_path / 'state.json'
    local.write_json(path, {'revision': 0, 'values': [0] * 32})

    def replace():
        for revision in range(1, 65):
            local.write_json(path, {'revision': revision, 'values': [revision] * 32})

    with ThreadPoolExecutor(max_workers=1) as executor:
        writer = executor.submit(replace)
        revision = 0
        while not writer.done():
            record = local.read_json(path)
            assert record['revision'] >= revision
            revision = record['revision']
            assert record['values'] == [revision] * 32
        writer.result()
    assert local.read_json(path) == {'revision': 64, 'values': [64] * 32}


def test_append_jsonl_completes_partial_writes_fsyncs_and_rejects_links(tmp_path, monkeypatch):
    path = tmp_path / 'events.jsonl'
    path.write_text('{"existing":true}\n', encoding='utf-8')
    original_write, original_fsync = os.write, os.fsync
    writes, synced = [], []

    def chunked_write(fd, data):
        chunk = bytes(data)[:3]
        writes.append(len(chunk))
        return original_write(fd, chunk)

    def recording_fsync(fd):
        synced.append(fd)
        return original_fsync(fd)

    monkeypatch.setattr(local.os, 'write', chunked_write)
    monkeypatch.setattr(local.os, 'fsync', recording_fsync)
    local.append_jsonl(path, {'text': '中文', 'n': 1})
    local.append_jsonl(path, {'text': 'two', 'n': 2})
    assert len(writes) > 2 and len(synced) == 2
    assert [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] == [
        {'existing': True}, {'text': '中文', 'n': 1}, {'text': 'two', 'n': 2},
    ]
    target = tmp_path / 'target.jsonl'
    target.write_text('{}\n', encoding='utf-8')
    link = tmp_path / 'link.jsonl'
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip('the platform does not create symbolic links for this user')
    with pytest.raises(ProjectError):
        local.append_jsonl(link, {'n': 3})
    assert target.read_text(encoding='utf-8') == '{}\n'
    folder = tmp_path / 'folder.jsonl'
    folder.mkdir()
    with pytest.raises(ProjectError):
        local.append_jsonl(folder, {'n': 4})
    assert list(folder.iterdir()) == []
    created = tmp_path / 'created.jsonl'
    local.append_jsonl(created, {'n': 5})
    if os.name != 'nt':
        assert stat.S_IMODE(created.stat().st_mode) == 0o600


def test_append_jsonl_adds_a_line_boundary_after_a_complete_line_without_newline(tmp_path):
    path = tmp_path / 'events.jsonl'
    path.write_text('{"existing":true}', encoding='utf-8')
    local.append_jsonl(path, {'n': 1})
    assert [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] == [
        {'existing': True}, {'n': 1},
    ]


def test_write_jsonl_replaces_atomically_and_cleans_temp_on_failure(tmp_path, monkeypatch):
    path = tmp_path / 'records.jsonl'
    local.write_jsonl(path, [{'n': 1}])
    original = path.read_bytes()

    def failing_replace(source, target):
        raise OSError(errno.EIO, 'replace failed')

    with monkeypatch.context() as patch:
        patch.setattr(local, '_replace_json', failing_replace)
        with pytest.raises(OSError):
            local.write_jsonl(path, [{'n': 2}])
    assert path.read_bytes() == original
    assert list(tmp_path.glob('.opendirector-*.tmp')) == []
    local.write_jsonl(path, [{'n': 2, 'text': '中文'}, {'n': 3}])
    assert [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] == [
        {'n': 2, 'text': '中文'}, {'n': 3},
    ]
    assert list(tmp_path.glob('.opendirector-*.tmp')) == []
    target = tmp_path / 'target.jsonl'
    target.write_text('{}\n', encoding='utf-8')
    link = tmp_path / 'link.jsonl'
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip('the platform does not create symbolic links for this user')
    with pytest.raises(ProjectError):
        local.write_jsonl(link, [{'n': 4}])
    assert target.read_text(encoding='utf-8') == '{}\n'
