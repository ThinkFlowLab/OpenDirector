from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_connection.paths import LinuxApplicationPaths, project_directory
from opendirector_connection.discovery import application_paths, data_key
from opendirector_local.bootstrap import create_runtime
from opendirector_local.lifecycle import HostLifecycle
from opendirector_local.platform import LinuxHostPlatform, WorkspaceState
from opendirector_local.workspace import WorkspaceSelection


@pytest.fixture
def selection():
    runtime = create_runtime()
    preferences = WorkspaceState(application_paths(), LinuxHostPlatform())
    host = HostLifecycle(runtime, workspace=preferences)
    manager = WorkspaceSelection(runtime, host)
    yield runtime, host, manager, preferences
    runtime.projects.close_all()


def enter(manager, identity=None):
    return manager.enter({'contractVersion': 1, 'projectId': identity})


def create(runtime, name):
    return runtime.commands.submit({'contractVersion': 1, 'projectId': None, 'operationId': str(uuid4()),
        'command': 'project.create', 'expectedVersions': [], 'payload': {'name': name}})['projectId']


def test_simultaneous_first_visits_create_one_real_default_canvas(selection):
    runtime, host, manager, preferences = selection
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: enter(manager), range(4)))
    identities = {r['state']['project']['id'] for r in results}
    assert len(identities) == 1
    state = results[0]['state']
    assert state['project']['name'] == '未命名画布' and state['nodes'] == [] and state['changeCursor'] == 1
    assert len(runtime.projects.list_projects()['projects']) == 1
    assert preferences.load()['lastProjectId'] == state['project']['id']
    assert all(r['workspace']['pendingStartProjectIds'] == [state['project']['id']] for r in results)
    assert preferences.load()['pendingStartProjectIds'] == [state['project']['id']]
    assert runtime.projects.store._database(state['project']['id']).is_relative_to(Path(results[0]['workspace']['projectsRoot']))


def test_selection_restores_last_canvas_and_sorts_recently_used(selection):
    runtime, host, manager, preferences = selection
    first = enter(manager)['state']['project']['id']
    second = create(runtime, '第二张画布')
    enter(manager, second)
    enter(manager, first)
    assert [p['id'] for p in manager.describe()['projects']] == [first, second]
    assert set(host.project_ids) == {first, second}  # Switching does not terminate other projects' work.
    runtime.projects.close_all()
    restored = create_runtime()
    restored_host = HostLifecycle(restored, workspace=preferences)
    try:
        restored_host.restore()
        result = enter(WorkspaceSelection(restored, restored_host))
        assert result['state']['project']['id'] == first
        assert len(result['workspace']['projects']) == 2
    finally:
        restored.projects.close_all()


def test_failed_selection_keeps_previous_preference_and_project(selection, monkeypatch):
    runtime, host, manager, preferences = selection
    first = enter(manager)['state']['project']['id']
    second = create(runtime, '不可打开的画布')
    previous = preferences.path.read_bytes()
    real_open = host.open_project
    def fail(identity,**kwargs):
        if identity == second: raise ContractError('PROJECT_BUSY', 'Occupied')
        return real_open(identity,**kwargs)
    monkeypatch.setattr(host, 'open_project', fail)
    with pytest.raises(ContractError, match='PROJECT_BUSY'): enter(manager, second)
    assert preferences.path.read_bytes() == previous and host.last_project_id == first
    assert runtime.projects.read(first)['project']['id'] == first
    with pytest.raises(ContractError, match='PROJECT_NOT_FOUND'): enter(manager, str(uuid4()))
    assert host.last_project_id == first


def test_default_start_survives_lost_creation_reply_and_completion_preserves_project(selection, monkeypatch):
    runtime, host, manager, preferences = selection
    submit = runtime.commands.submit
    def lost(*args, **kwargs):
        submit(*args, **kwargs)
        raise OSError('lost creation reply')
    monkeypatch.setattr(runtime.commands, 'submit', lost)
    with pytest.raises(OSError, match='lost creation reply'):
        enter(manager)
    monkeypatch.setattr(runtime.commands, 'submit', submit)
    result = enter(manager)
    identity = result['state']['project']['id']
    assert len(result['workspace']['projects']) == 1
    assert result['workspace']['pendingStartProjectIds'] == [identity]
    before = runtime.projects.read(identity)
    runtime.projects.close_all()
    restored = create_runtime()
    restored_host = HostLifecycle(restored, workspace=preferences)
    try:
        restored_host.restore()
        selection = WorkspaceSelection(restored, restored_host)
        assert enter(selection)['workspace']['pendingStartProjectIds'] == [identity]
        value = {'contractVersion': 1, 'projectId': identity}
        assert selection.complete_start(value)['pendingStartProjectIds'] == []
        assert selection.complete_start(value)['pendingStartProjectIds'] == []
        assert preferences.load()['pendingStartProjectIds'] == []
        assert restored.projects.read(identity) == before
    finally:
        restored.archives.close();restored.processes.shutdown();restored.projects.close_all()


def test_existing_empty_project_does_not_get_start_hint(selection):
    runtime, host, manager, preferences = selection
    identity = create(runtime, '已有空工程')
    assert enter(manager)['workspace']['pendingStartProjectIds'] == []
    assert runtime.projects.read(identity)['nodes'] == []
    assert len(manager.describe()['projects']) == 1


def test_default_intent_write_failure_does_not_create_project_and_completion_failure_can_retry(selection, monkeypatch):
    runtime, host, manager, preferences = selection
    save = preferences.save
    def fail(_):raise OSError('disk full')
    monkeypatch.setattr(preferences, 'save', fail)
    with pytest.raises(OSError, match='disk full'):enter(manager)
    assert runtime.projects.list_projects()['projects'] == []
    assert host.pending_start_project_ids == set()
    monkeypatch.setattr(preferences, 'save', save)
    identity = enter(manager)['state']['project']['id']
    monkeypatch.setattr(preferences, 'save', fail)
    value = {'contractVersion': 1, 'projectId': identity}
    with pytest.raises(OSError, match='disk full'):manager.complete_start(value)
    assert manager.describe()['pendingStartProjectIds'] == [identity]
    monkeypatch.setattr(preferences, 'save', save)
    assert manager.complete_start(value)['pendingStartProjectIds'] == []


def test_bad_projects_and_legacy_projects_are_not_treated_as_an_empty_directory(selection):
    runtime, _host, manager, _preferences = selection
    root = runtime.projects.store.root
    (root / 'damaged').mkdir(parents=True)
    result = enter(manager)
    assert result['state'] is None and result['workspace']['issues']
    assert result['workspace']['projects'] == []
    (root / 'damaged').rmdir()
    legacy = runtime.paths.application_paths().data / 'projects' / str(uuid4())
    legacy.mkdir(parents=True)
    result = enter(manager)
    assert result['state'] is None and result['workspace']['legacyProjectsRoot'] == str(legacy.parent)
    assert legacy.exists() and result['workspace']['projects'] == []


def test_explicit_projects_directory_and_source_default_are_cwd_independent(tmp_path, monkeypatch):
    override = tmp_path / 'fixed' / 'projects'
    one = LinuxApplicationPaths(tmp_path, {'OPENDIRECTOR_PROJECTS_DIR': str(override)}).application_paths()
    monkeypatch.chdir(tmp_path)
    two = LinuxApplicationPaths(tmp_path, {'OPENDIRECTOR_PROJECTS_DIR': str(override)}).application_paths()
    assert project_directory(one) == project_directory(two) == override
    assert data_key(one) == data_key(two)
    source = LinuxApplicationPaths(tmp_path, {}).application_paths()
    assert project_directory(source) == Path(__file__).resolve().parents[2] / 'projects'
    with pytest.raises(ContractError, match='INVALID_PROJECT_ROOT'):
        LinuxApplicationPaths(tmp_path, {'OPENDIRECTOR_PROJECTS_DIR': 'relative'}).application_paths()
